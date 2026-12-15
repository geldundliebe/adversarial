#!/usr/bin/env python3
"""Free-form adversarial critique by a different model family. The critic, not the gate.

    critique.py BRIEF.md --out TRANSCRIPT.md [--source FILE ...]
    critique.py BRIEF.md --out TRANSCRIPT.md --round2 PREVIOUS.md

Not to be confused with a pre-flight GATE, which rules a fixed set of checks and whose
validate() raises unless the reply carries exactly those ids, so any argument outside them is
discarded by the schema. This has no schema, and nothing is discarded.

The vendor split is deliberate and load-bearing: the critic must not be the same model family as
whatever produced the work, so a flaw the generator cannot see is not a flaw the critic passes.

The review prose lives in critique-prompt.md beside this file, not in this file, so rewriting
the brief is not a code change. That split exists because the prose was rewritten six times in
three days while the I/O below did not change once.

Writes the streamed transcript to --out. Exit codes are deliberately NOT the gate's: a transport
failure here must never be readable as an adversarial verdict.

Exit codes:  0 = a critique was produced      2 = usage or credential error
             3 = the model returned nothing   4 = the API failed or timed out
             5 = --require-marking, and a numbered finding carries no [V]/[I]
"""
import argparse
import contextlib
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# The live name, not the "deepseek-reasoner" alias this used to send. DeepSeek retired that
# alias on 2026-07-24; it still resolves and reports back "model":"deepseek-v4-flash", but it is
# gone from GET /models, so it is grace rather than contract. A name that can stop resolving
# without warning breaks every installed copy at the same moment.
MODEL = "deepseek-v4-flash"
BASE_URL = "https://api.deepseek.com"
KEYCHAIN_SERVICE = "deepseek-api-key"
# Beside the script, so the skill folder is self-contained wherever it is copied.
PROMPT_FILE = Path(__file__).resolve().parent / "critique-prompt.md"
# --mode research swaps the review prose only; the I/O, marking gate and sidecar are shared.
PROMPT_FILES = {"default": PROMPT_FILE,
                "research": PROMPT_FILE.with_name("critique-prompt-research.md")}
# Opt-in, because it is a shared path: everything --source pastes ends up in it, world-readable
# under a typical umask, appended forever. Off by default; set CRITIQUE_LIVE_LOG to a path to
# watch a run with tail -f. Writes to it are best-effort - a full disk must not fail a critique.
LIVE_LOG = os.environ.get("CRITIQUE_LIVE_LOG")
MAX_INPUT_BYTES = 400_000      # ~100k tokens; beyond this the call fails mid-run
DEFAULT_TIMEOUT = 900          # an unattended hang is a silent failure, so bound it
# DeepSeek's thinking mode defaults to effort "high", which spent 98% of its output budget
# reasoning and returned a shorter critique than "low" did. --deep buys it back when a decision
# earns it. Accepted values are low, high and max; medium and xhigh both map to high.
EFFORT_DEFAULT = "low"
EFFORT_DEEP = "high"


class CredentialError(Exception):
    """A rejected key. Exit 2, because it is the user's setup and not a transport failure."""


def die(msg, code=2):
    print(f"critique: ERROR - {msg}", file=sys.stderr)
    sys.exit(code)


def api_key():
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, check=True,
        )
        return out.stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        # The env var is the path that works everywhere, so it is the one the error teaches.
        # This used to offer only the macOS Keychain command, which is unusable advice on Linux.
        msg = ["no DEEPSEEK_API_KEY in the environment.",
               '  Set it:   export DEEPSEEK_API_KEY="sk-..."',
               "  Persist:  add that line to ~/.zshrc (zsh) or ~/.bashrc (bash), then open a "
               "new terminal.",
               "  Get one:  https://platform.deepseek.com -> API keys. DeepSeek is prepaid, so "
               "add credit too."]
        if sys.platform == "darwin":
            msg += [f"  macOS:    it can live in the Keychain instead of a dotfile, under the "
                    f"service {KEYCHAIN_SERVICE!r}:",
                    f"            security add-generic-password -s {KEYCHAIN_SERVICE} "
                    f"-a $USER -w"]
        die("\n".join(msg))


# The two literals the prompt mandates, and nothing else. Matching bold, (V), [X] or the bare
# words made the gate fail-open: "I have not verified any claim, and I inferred nothing" passed
# it. Widening the regex chased whatever the model improvised; pinning the form in the prompt is
# the end that was actually wrong.
MARKING_RE = re.compile(r"\[[VI]\]")
# Only numbered findings can carry a marking. Requiring one from every heading rejected four of
# six real critiques, because headings also cover meta sections with no claims of their own -
# "## Concessions", "## Priority order" - and the intro sentence under "## Findings". Anything
# unnumbered falls into the preceding finding and is not checked.
SECTION_RE = re.compile(r"^\s{0,3}(?:#{2,4}\s+|\*\*)(?:Finding\s+)?\d+(?:[.):]|\s)", re.M)
# Markings inside a fenced block are quotation, not assertion. Counting them let a reply satisfy
# the gate by pasting the marking scheme into an example - the same "quoted it" bypass the strict
# literals were meant to close, one level down.
FENCE_RE = re.compile(r"^\s{0,3}```.*?^\s{0,3}```", re.M | re.S)
# Same reason, inline. A critique OF this project quotes the scheme constantly, so a section
# whose only marking was a backticked mention counted as covered.
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def backticked(content):
    """How many markings sit inside inline code, outside fences - for the error text only, so a
    critic that wrote every marking as `[V]` is told why the gate refused it."""
    return sum(len(MARKING_RE.findall(m)) for m in INLINE_CODE_RE.findall(FENCE_RE.sub("", content)))


def is_marked(content):
    """Does every numbered finding carry a [V]/[I] of its own, ignoring quoted text?

    A floor, not a proof - no code can count claims. A reply that runs its findings together as
    unnumbered prose presents as preamble and is not checked at all. It catches the accident it
    was built for, a critique that marks its first finding and then forgets, and it does not
    survive an adversary who is trying. The docs say exactly that.
    """
    prose = INLINE_CODE_RE.sub("", FENCE_RE.sub("", content))
    bounds = [m.start() for m in SECTION_RE.finditer(prose)]
    if not bounds:
        return bool(MARKING_RE.search(prose))
    # Anything before the first boundary is a preamble, not a finding, so it is not required to
    # carry a marking - but a marking there must not be able to cover the findings that follow.
    # Anything before the first numbered finding is preamble - a container heading, an intro
    # sentence, a scope note - and asserts nothing that could carry a marking.
    sections = [prose[a:b] for a, b in zip(bounds, bounds[1:] + [len(prose)])]
    return all(MARKING_RE.search(s) for s in sections)


def findings_path(out_path):
    """Where a run records its findings verbatim, for round 2 to read back."""
    return Path(str(out_path) + ".findings")


# The line a sidecar carries when some numbered finding had no mark of its own. It holds neither
# marking token, so it cannot make an unmarked sidecar look marked to a reader that greps for one.
UNMARKED_FLAG = ("[unmarked] a numbered finding above carries no mark of its own; treat every "
                 "claim in this file as inferred")


def scrub_identity(text):
    """Replace the owner's home path with ~ and the login name with <user> before text leaves the
    machine. Both come from the running environment ($HOME, getpass), never a literal. A name under
    three characters is left alone: as a word it would mangle ordinary prose."""
    home = os.environ.get("HOME", "").rstrip("/")
    if len(home) > 1:
        text = text.replace(home, "~")
    try:
        name = getpass.getuser()
    except Exception:
        name = ""
    if len(name) >= 3:
        text = re.sub(rf"\b{re.escape(name)}\b", "<user>", text)
    return text


# The transcript's [reasoning]/[findings] markers are for a human reading the file. Round 2 must
# never parse them, and three attempts proved why: the model reproduces any marker it is shown,
# and the source of this script is routinely pasted into briefs. First-match returned prose the
# model had quoted in its reasoning. Fence-skipping broke on a single unbalanced ``` and silently
# fell back to the whole transcript. Last-match was defeated by a critique that demonstrated the
# bug by writing the marker inside its own findings - it dropped 130k of 137k characters and
# reported success. There is no parse of model output that a model cannot break, so the findings
# are written to a sidecar at the moment they are known and read back from there.


PLAN_DECL = re.compile(r"^<!--\s*project:", re.M)
PREFLIGHT = Path(__file__).resolve().parents[2] / "scripts" / "run_preflight.py"


def preflight_or_die(paths):
    """A plan (an input carrying the project declaration every plan opens with) must pass the free
    pre-flight before it is sent: a fix made after the critique changes the plan's sha and costs a
    second paid critique (CSR-95). Refuses with the pre-flight's own output, spending no tokens.
    No scripts/run_preflight.py beside the skill (a project-local install) means no check."""
    if not PREFLIGHT.is_file():
        return
    for p in paths:
        if not PLAN_DECL.search(Path(p).read_text()):
            continue
        r = subprocess.run([sys.executable, str(PREFLIGHT), "--check", str(p)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            die(f"{p} fails the plan pre-flight, so it was not sent (no critic tokens spent). "
                f"Fix it, then re-run:\n{r.stdout}{r.stderr}".rstrip())


def build_input(brief_path, sources, round2_path):
    """Return (text, {source: plan_sha256}). The hash is of the very bytes pasted - a second read
    would let an edit between the two go unseen. It is plan_sha256, not the raw digest: a pre-flight
    pass marker appended mid-run is not an edit, and a raw digest dropped the gate binding over it
    (2026-11-09: a plan's critique and its pre-flight ran together, and the gate refused the plan)."""
    parts = []
    hashes = {}
    if round2_path:
        sidecar = findings_path(round2_path)
        prev = sidecar.read_text().strip()
        if not prev:
            die(f"{sidecar} is empty, so there is nothing to feed back")
        parts.append(
            "# Round 2\n\nYou reviewed an earlier version of this. Your findings are below,\n"
            "then the revision. Rule on ONE question first: did the revision actually close\n"
            "these, or paper over them? Then find what is still wrong. Do not re-litigate\n"
            "points that were accepted and fixed.\n\n"
            "## YOUR EARLIER FINDINGS\n\n" + prev + "\n\n---\n")
    braw = Path(brief_path).read_bytes()
    hashes[brief_path] = plan_sha256(braw.decode())
    parts.append(strip_deferred(braw.decode()))
    for s in sources:
        p = Path(s)
        if not p.is_file():
            die(f"--source {s}: no such file")
        lang = {"py": "python", "sh": "bash", "json": "json", "md": "markdown"}.get(
            p.suffix.lstrip("."), "")
        raw = p.read_bytes()
        hashes[s] = plan_sha256(raw.decode())
        text = raw.decode()
        kept = strip_deferred(text) if lang == "markdown" else text
        cut = kept != "\n".join(text.splitlines()) and lang == "markdown"  # splitlines drops the last newline
        body, how = (kept, "verbatim, its deferred sections left out") if cut else (text, "verbatim")
        parts.append(f"\n---\n\n### SOURCE, pasted {how}: `{p}`\n\n```{lang}\n"
                     f"{body}\n```\n")
    text = "\n".join(parts)
    size = len(text.encode("utf-8"))
    if size > MAX_INPUT_BYTES:
        die(f"input is {size:,} bytes, over the {MAX_INPUT_BYTES:,} cap. Split the brief - "
            f"focused briefs have produced better findings than one large one anyway.")
    return text, hashes


def sse_chunks(key, system, user, timeout, effort, **extra):
    """POST the completion and yield each streamed JSON chunk as a dict.

    Stdlib only, deliberately. The whole install instruction for this script is "put your
    DeepSeek token here"; a pip dependency would put a package manager in front of that
    sentence, and on macOS an externally-managed-environment error in front of the package
    manager. The API is a single POST returning server-sent events, so urllib is enough.

    `timeout` bounds each socket read, not the whole run - the guard that matters here is a
    stream that stops producing chunks, not one that takes a long time to finish.
    """
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": 0,
        "reasoning_effort": effort,
        "stream": True,
        "stream_options": {"include_usage": True},
        **extra,                              # e.g. response_format, from a caller
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions", data=body,
        headers={"Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "Accept": "text/event-stream"},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        # The body carries the real reason - a bad key, no credit, a rejected parameter.
        detail = " ".join(e.read().decode("utf-8", "replace")[:500].split())
        if e.code in (401, 403):
            raise CredentialError(f"HTTP {e.code}: {detail}") from None
        if e.code == 402:
            raise CredentialError(
                f"HTTP 402: the key is valid but the account has no credit. {detail}") from None
        raise RuntimeError(f"HTTP {e.code} from {BASE_URL}: {detail}") from None
    # Fail closed on every path. A dropped frame and a finished critique must never have the
    # same observable shape - that is the whole contract this script exists to keep.
    def parse(payload):
        try:
            return json.loads(payload)
        except ValueError:
            raise RuntimeError(
                "a streamed frame was not valid JSON, so the reply is incomplete. This is a "
                f"transport failure, not a verdict. Frame began: {payload[:120]!r}") from None

    with resp:
        data_lines, done = [], False
        for raw in resp:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith("data:"):
                # One SSE event may span several data: lines, joined with newlines. Exactly one
                # leading space is part of the framing; any further whitespace is payload.
                chunk = line[5:]
                data_lines.append(chunk[1:] if chunk.startswith(" ") else chunk)
                continue
            if line:
                continue                      # event:, id:, retry:, ": " comments - unused here
            if not data_lines:
                continue                      # blank line with nothing pending
            payload, data_lines = "\n".join(data_lines), []
            if payload == "[DONE]":
                done = True
                break
            yield parse(payload)
        else:
            # The body ended without a blank line to close the last event.
            if data_lines:
                payload = "\n".join(data_lines)
                if payload == "[DONE]":
                    done = True
                else:
                    yield parse(payload)
        if not done:
            raise RuntimeError(
                "the stream ended without a [DONE] frame, so the reply is truncated. This is a "
                "transport failure, not a verdict. Re-run it.")


def deltas(chunks, answer_header):
    """Split streamed chunks into (kind, value): "usage", "finish", and the displayable
    "header", "reasoning" and "content". Shared with callers that import it.

    The model streams chain-of-thought on its own field. Show it, but it is never the
    answer - a run can spend its whole budget there and return nothing.
    """
    in_reasoning = False
    for chunk in chunks:
        if chunk.get("usage"):
            yield "usage", chunk["usage"]
        choices = chunk.get("choices") or []
        if not choices:
            continue                          # the usage-only final frame carries no choices
        if choices[0].get("finish_reason"):
            yield "finish", choices[0]["finish_reason"]
        d = choices[0].get("delta") or {}
        r = d.get("reasoning_content")
        if r:
            if not in_reasoning:
                yield "header", "\n[reasoning]\n"
                in_reasoning = True
            yield "reasoning", r
            continue
        piece = d.get("content") or ""
        if piece and in_reasoning:
            yield "header", f"\n\n{answer_header}\n"
            in_reasoning = False
        if piece:
            yield "content", piece


def stream(key, system, user, out_path, timeout, effort):
    """Stream to a .partial beside --out. Return (content, reasoning_chars, usage, partial).

    --out is never written here. A truncated stream used to leave a file carrying a header,
    [reasoning], [findings] and content - the exact shape of a finished critique - with the exit
    code as the only difference, while SKILL.md tells the reader to go and read the file. The
    caller promotes the partial only once the run is known to have produced a critique; on any
    failure it is left as <out>.incomplete, named in the error, and --out is untouched.
    """
    # A unique name per run, in --out's own directory so the later rename stays on one
    # filesystem. A fixed <out>.partial was a corruption path: two runs sharing an --out would
    # have one truncate the other's finished file, and the rename would publish the truncation.
    # mkstemp also creates with O_EXCL and mode 600, which covers the symlink case for free.
    fd, partial_name = tempfile.mkstemp(dir=out_path.parent, prefix=out_path.name + ".",
                                        suffix=".partial")
    partial = Path(partial_name)
    out = os.fdopen(fd, "w")
    live = open(LIVE_LOG, "a") if LIVE_LOG else None
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    header = f"\n===== {stamp} {MODEL} =====\n"
    out.write(header)

    def to_live(t):
        """Best effort. A full disk on the watch log must never fail a critique."""
        if live is None:
            return
        try:
            live.write(t)
        except OSError:
            pass

    to_live(header)

    def emit(t):
        print(t, end="", flush=True)
        out.write(t)
        out.flush()
        to_live(t)

    content, reasoning_chars, usage, finish = [], 0, None, None
    try:
        for kind, v in deltas(sse_chunks(key, system, user, timeout, effort), "[findings]"):
            if kind == "usage":
                usage = v
            elif kind == "finish":
                finish = v
            else:
                emit(v)
                if kind == "reasoning":
                    reasoning_chars += len(v)
                elif kind == "content":
                    content.append(v)
        # A reply cut off at the token limit still ends with a well-formed [DONE], so the
        # transport checks above all pass and the result has the exact shape of a finished
        # critique. The only signal that the model stopped against its will is finish_reason,
        # and nothing here used to read it. Absent is fine - not every deployment sends one.
        if finish is not None and finish != "stop":
            raise RuntimeError(
                f"the model stopped with finish_reason={finish!r}, not 'stop', so the reply is "
                f"truncated. This is a transport failure, not a verdict. Re-run it, and if it "
                f"was 'length', split the brief.")
    except BaseException:
        # Salvage first, cosmetics last. emit() writes to the same fd whose failure may be why
        # we are here, so writing before the close and rename meant neither ran, while main()
        # still sent the reader to an <out>.incomplete that was never created.
        try:
            out.close()
        except OSError:
            pass
        if live:
            try:
                live.close()
            except OSError:
                pass
        broken = Path(str(out_path) + ".incomplete")
        partial.replace(broken)
        print(flush=True)
        raise
    emit("\n")
    out.close()
    if live:
        live.close()
    return "".join(content), reasoning_chars, usage, partial


def rebind(round_out, plan_path):
    """No-LLM rebind (R29): bind a marked sidecar from any round to PLAN's current text, so a plan
    edited to answer its findings passes the gate without another round; one marked round binds
    (CSR-280). Writes a new sidecar beside the old one and logs it. Repeatable."""
    sc = findings_path(round_out)
    if not sc.is_file():
        die(f"--rebind: {sc} does not exist")
    lines = sc.read_text().splitlines()
    bind_re = re.compile(r"^(brief|source)-sha256: ([0-9a-f]{64})$")
    body = [l for l in lines if not bind_re.match(l.strip()) and l.strip() != "round: 2"]
    # A sidecar flagged UNMARKED_FLAG was written on purpose (exit 5 or an unmarked reply): the
    # flag stays in the rebound file, so the gap is visible to whoever reads it.
    if UNMARKED_FLAG not in [l.strip() for l in lines] and not is_marked("\n".join(body)):
        die(f"--rebind: {sc} carries no [V]/[I] marking on every finding; refusing")
    old = next((m.group(2) for m in map(bind_re.match, map(str.strip, lines))
                if m and m.group(1) == "brief"), "")
    try:
        new = plan_sha256(Path(plan_path).read_text())
    except (OSError, UnicodeDecodeError) as e:
        die(f"--rebind: cannot read plan {plan_path}: {e}")
    dest = Path(f"{round_out}.rebind-{new[:12]}.findings")
    dest.write_text("\n".join(body).rstrip("\n") + f"\n\nbrief-sha256: {new}\n"
                    f"rebind-of: {round_out}\nrebound-from-sha256: {old}\n")
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks"))
        from gate_log import log
        log("critique-rebind", "allow", f"rebound {round_out} to {new[:12]} ({plan_path})", "critique.py")
    except Exception:
        pass  # logging must never fail the rebind
    print(f"critique: rebound findings written to {dest}")


def main():
    if "--rebind" in sys.argv[1:]:
        rp = argparse.ArgumentParser(prog="critique.py")
        rp.add_argument("--rebind", nargs=2, required=True, metavar=("ROUND_OUT", "PLAN"),
                        help="no API call: bind a marked sidecar from any round to PLAN's current text")
        return rebind(*rp.parse_args().rebind)
    ap = argparse.ArgumentParser(description="Adversarial critique. Free-form, no schema.")
    ap.add_argument("brief", help="markdown file: what you want attacked, and the questions")
    ap.add_argument("--out", required=True,
                    help="transcript file (must not exist; never appended)")
    ap.add_argument("--source", action="append", default=[], metavar="FILE",
                    help="paste a file verbatim into the brief; repeatable")
    ap.add_argument("--round2", metavar="TRANSCRIPT",
                    help="feed a previous transcript's findings back and ask if they were closed")
    ap.add_argument("--mode", choices=sorted(PROMPT_FILES), default="default",
                    help="review prose: 'research' attacks a research corpus (claims vs sources, "
                         "tier inflation, blindspots, contradictions) instead of a design")
    ap.add_argument("--system", default=None,
                    help=f"review prose, overriding --mode (default {PROMPT_FILE})")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds")
    ap.add_argument("--deep", action="store_true",
                    help=f"reason at {EFFORT_DEEP!r} instead of {EFFORT_DEFAULT!r}: roughly six "
                         f"times the wall clock and five times the cost, for a decision that "
                         f"earns it")
    ap.add_argument("--require-marking", action="store_true",
                    help="exit 5 unless every numbered finding carries its own [V]/[I]")
    ap.add_argument("--worker", action="store_true",
                    help="worker mode: run --system as-is; the reply is data, so skip the "
                         "[V]/[I] marking check and write no findings sidecar")
    args = ap.parse_args()
    if args.worker and not args.system:
        die("--worker needs --system: a worker has no default prompt")
    if args.worker and args.round2:
        die("--worker has no sidecar, so it cannot be combined with --round2")

    args.system = args.system or str(PROMPT_FILES[args.mode])
    # Every usage error is settled before the call. A bad --out path used to surface after the
    # model had already been paid for, reported as "the API call failed" with the API's exit code.
    if not Path(args.brief).is_file():
        die(f"no such brief: {args.brief}")
    if not Path(args.system).is_file():
        die(f"no review prose at {args.system}")
    if args.round2:
        if not Path(args.round2).is_file():
            die(f"no such round 2 transcript: {args.round2}")
        if not findings_path(args.round2).is_file():
            die(f"{args.round2} has no {findings_path(args.round2).name} beside it, so its "
                f"findings were never recorded. Only a run that exited 0 writes one - check "
                f"whether round 1 actually succeeded, and re-run it if not.")
    out = Path(args.out)
    if out.is_dir():
        die(f"--out is a directory: {out}")
    if not out.parent.is_dir():
        die(f"--out points into a directory that does not exist: {out.parent}")
    # Never append: a later reader saw stale critiques above the new one and could not tell which
    # run a finding came from. One file, one run; a new round gets a new path.
    if out.exists():
        die(f"--out already exists: {out}. This script never appends - pick a new path "
            f"(e.g. round1b.md).")
    if findings_path(out).exists():
        die(f"{findings_path(out)} is a findings sidecar from an earlier run and would be "
            f"overwritten or confused with this run. Pick a new --out path.")
    # An unreadable input (mode 000, not UTF-8, gone since the is_file checks) used to escape as a
    # traceback with exit 1, a code the docs never list. It is a usage error, caught before any call.
    try:
        system = Path(args.system).read_text()
        # The source hashes are re-checked before promotion: an edit while the run is in flight
        # means the critic reviewed an old copy, which nothing else would show.
        user, src_hashes = build_input(args.brief, args.source, args.round2)
    except (OSError, UnicodeDecodeError) as e:
        die(f"could not read an input file: {e}")

    if args.mode == "default" and not args.worker:
        try:
            preflight_or_die([args.brief, *args.source])
        except (OSError, UnicodeDecodeError) as e:
            die(f"could not read an input file: {e}")

    key = api_key()

    effort = EFFORT_DEEP if args.deep else EFFORT_DEFAULT
    print(f"critique: {MODEL}, effort {effort}, {len(user.encode()):,} bytes in"
          + (f", {len(args.source)} source file(s)" if args.source else "")
          + (", round 2" if args.round2 else "")
          + (", research mode" if args.mode == "research" else ""))
    try:
        content, reasoning_chars, usage, partial = stream(
            key, system, scrub_identity(user), out, args.timeout, effort)
    except CredentialError as e:
        die(f"the API rejected the key: {e}\n"
            f"  Check DEEPSEEK_API_KEY, or the {KEYCHAIN_SERVICE!r} Keychain entry.")
    except Exception as e:
        # Name the partial only if it is really there. The rename can be skipped when the failure
        # was itself a write error, and pointing the reader at a file that does not exist is a
        # worse error message than admitting there is nothing to read.
        broken = Path(str(out) + ".incomplete")
        where = (f"  The partial transcript is at {broken} - it is NOT a verdict."
                 if broken.exists() else
                 "  No partial transcript survived, and --out was not touched.")
        die(f"the API call failed: {type(e).__name__}: {e}\n{where}", code=4)

    if usage:
        print(f"critique: {usage.get('prompt_tokens')} in / "
              f"{usage.get('completion_tokens')} out tokens")

    # The failure this exists to catch: a run that spends its whole budget in reasoning_content
    # and returns nothing. Two of four calls did this on 2026-08-29, and the harness of the day
    # wrote a transcript and exited 0, so three failures were reported as successes.
    if not content.strip():
        broken = Path(str(out) + ".incomplete")
        partial.replace(broken)
        die(f"the model returned no answer - {reasoning_chars:,} characters of reasoning and "
            f"empty content. This is a transport failure, not a verdict. Re-run it; the same "
            f"input has succeeded on retry.\n"
            f"  The reasoning is at {broken}, kept out of {out} so a later --round2 cannot "
            f"mistake it for findings.", code=3)

    # An unmarked reply is not a failure - a short brief gets a short answer - but the reader is
    # told to treat unmarked claims as inferred, so it must be visible in the artifact itself.
    marked = args.worker or is_marked(content)
    trailer = "" if marked else (
        "\n[unmarked] A numbered finding here carries no [V]/[I] of its own. Treat "
        "every factual claim "
        "in it as inferred and check it against source.\n")

    for s, h in src_hashes.items():
        try:
            now = plan_sha256(Path(s).read_text())
        except (OSError, UnicodeDecodeError):
            now = None
        if now != h:
            print(f"critique: WARNING - {s} changed during this run - this critique reviewed "
                  f"the copy read at launch.", file=sys.stderr)
            trailer += (f"\n[source-changed] {s} changed during this run - this critique "
                        f"reviewed the copy read at launch\n")

    # Promotion is atomic: write the whole new content to a unique temp beside --out, then
    # link it into place. Writing --out in place meant a crash mid-write could leave it holding half a
    # transcript. The temp name must be unique for the same reason the partial's is - a fixed
    # .promote let a second run truncate the first run's finished file before its rename, so
    # --out ended up with neither the old content nor the new one.
    # Every step below can raise OSError. Uncaught, a full disk gave Python's exit 1 - a code the
    # docs never list - possibly after the link had already promoted the file. Map it to 4 and
    # say which side of the rename it fell on, which is all the reader needs to know.
    try:
        fd, tmp_name = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".promote")
        with os.fdopen(fd, "w") as dst:
            dst.write(partial.read_text() + trailer)
        os.chmod(tmp_name, 0o644)      # mkstemp gives 600; --out is a file the user reads
        # link, not replace: link refuses an --out that appeared since the launch check (a second
        # run on the same path), where replace would silently discard the run that got there first.
        try:
            os.link(tmp_name, out)
        finally:
            with contextlib.suppress(OSError):   # a stray temp must not misreport the promotion
                os.unlink(tmp_name)
    except OSError as e:
        die(f"the critique was received but could not be written: {e}\n"
            f"  {out} was NOT updated. The text is at {partial}, so nothing is lost.", code=4)
    try:
        partial.unlink()
    except OSError:
        pass                           # a stray temp is untidy, not a failure worth an exit code

    def write_sidecar():
        # The findings, exactly as received, for --round2 to read back without parsing anything.
        # This is past the rename, so --out already holds the critique. Say so - a reader who is told
        # only "it failed" would re-run a critique they have already paid for and already have.
        # Then one sha line per input this run reviewed, so a gate can tell WHICH plan the
        # critique backs. A source edited mid-run is left out: the critic saw the
        # launch copy, so binding the new text would vouch for words it never read. The brief too.
        # An unmarked reply carries UNMARKED_FLAG, so --rebind accepts it with the flag visible.
        try:
            binds = ["round: 2"] if args.round2 else []
            for s, h in src_hashes.items():
                if plan_sha256(Path(s).read_text()) == h:
                    kind = "brief" if s == args.brief else "source"
                    binds.append(f"{kind}-sha256: {h}")
            flag = "" if marked else UNMARKED_FLAG + "\n\n"
            findings_path(out).write_text(
                content.rstrip("\n") + "\n\n" + flag + "\n".join(binds) + "\n")
        except (OSError, UnicodeDecodeError) as e:
            die(f"the critique is in {out}, but its findings sidecar could not be written: {e}\n"
                f"  Nothing is lost. --round2 needs the sidecar, so re-run or copy the findings out "
                f"of {out} by hand.", code=4)

    if not marked:
        n = backticked(content)
        why = f" {n} markings were inside backticks, which do not count." if n else ""
        print("critique: WARNING - a numbered finding carries no [V]/[I] of its own. "
              f"Treat every factual claim in it as inferred.{why}", file=sys.stderr)
        if args.require_marking:
            write_sidecar()
            die(f"a numbered finding carries no [V]/[I] of its own, and --require-marking was "
                f"given.{why} The critique is in {out}; its findings sidecar "
                f"{findings_path(out)} was written flagged [unmarked], so --rebind and --round2 "
                f"can use it, with every claim treated as inferred.", code=5)

    if args.worker:
        print(f"critique: worker reply written to {out}")
        return
    write_sidecar()
    print(f"critique: findings written to {out}")


# The pre-flight pass marker a plan checker appends as a plan's last line.
PREFLIGHT_LINE = re.compile(r"^<!--\s*preflight:.*-->$")
VOLATILE_SECTIONS = {"context", "blindspots", "carried knowledge"}
# Deferred work the critic must not review: a plan's later items are not its route (CSR-23).
DEFERRED_HEADING = re.compile(r"^(?:not in this plan|later(?: work)?|out of scope|deferred|next plans?)\b")


def kept_lines(text, drop):
    """text's lines outside every level-1/2 section whose lowercased heading drop() accepts;
    any level-1/2 heading ends the previous section, and a heading inside a code fence is content."""
    out, skip, fence = [], False, False
    for l in text.splitlines():
        if l.lstrip().startswith(("```", "~~~")):
            fence = not fence
        elif not fence and re.match(r"#{1,2} ", l):
            skip = drop(l.lstrip("#").strip().lower())
        if not skip:
            out.append(l)
    return out


def strip_deferred(text):
    """A markdown plan without its deferred sections (DEFERRED_HEADING), as the critic is sent it.
    The gate binding still hashes the whole text."""
    return "\n".join(kept_lines(text, lambda h: bool(DEFERRED_HEADING.match(h))))


def plan_sha256(text):
    """sha256 of a text as a gate compares a plan: lines right-stripped, the pre-flight
    marker line dropped, blank ends trimmed. The plan file usually reaches this script as a
    --source before pre-flight passes, while ExitPlanMode carries the file's text with the marker,
    so both sides normalise here, in one function the gate imports."""
    # volatile sections: folding a critique's findings into them must not void it
    lines = [l.rstrip() for l in kept_lines(text, VOLATILE_SECTIONS.__contains__)
             if not PREFLIGHT_LINE.match(l.strip())]
    return hashlib.sha256("\n".join(lines).strip().encode("utf-8")).hexdigest()


if __name__ == "__main__":
    main()
