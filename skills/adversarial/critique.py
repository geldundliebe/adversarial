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
# Opt-in, because it is a shared path: everything --source pastes ends up in it, world-readable
# under a typical umask, appended forever. Off by default; set CRITIQUE_LIVE_LOG to a path to
# watch a run with tail -f. Writes to it are best-effort - a full disk must not fail a critique.
LIVE_LOG = os.environ.get("CRITIQUE_LIVE_LOG")
MAX_INPUT_BYTES = 400_000      # ~100k tokens; beyond this the call fails mid-run
DEFAULT_TIMEOUT = 900          # an unattended hang is a silent failure, so bound it
# DeepSeek runs thinking mode on by default at effort "high", and nothing here used to say
# otherwise. Measured on one brief with ~400 lines of source pasted: "high" took 322.7s and spent
# 35,223 of its 35,993 output tokens on reasoning to return 3,017 characters of findings; "low"
# took 54.8s and returned 5,117. Both found the same top-severity bug. The deliberation was
# buying terser prose, not more findings, so the default is the fast one and --deep buys the
# other. Accepted values are low, high and max; medium and xhigh both map to high.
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


# The two literals the prompt now mandates, and nothing else. This used to also match bold and
# bracketed X, (V), and the bare words "verified" and "inferred" anywhere in the reply, which made
# the gate fail-open: the sentence "I have not verified any claim, and I inferred nothing from the
# source" satisfied it, and so did a reply that merely quoted the marking scheme. Four real
# critiques were marking in six different formats, including [X] - a category the prompt never
# defined - because the prompt asked for marking without naming a form. Widening the regex to
# chase whatever the model improvised was the wrong end to fix; the prompt now pins [V] and [I],
# so this can be strict without the false negatives that widening was papering over.
MARKING_RE = re.compile(r"\[[VI]\]")
# Only NUMBERED findings are things that can be marked. Treating every heading as a finding was
# wrong in three separate ways, all found by measuring the gate against six real critiques: it
# demanded a marking from meta sections that legitimately have no claims of their own
# ("## Priority order", "## Concessions", "## What I could not rule on"), from bare container
# headings, and from the ordinary intro sentence a model writes under "## Findings" before its
# first numbered item. Four of the six were rejected. Findings are numbered in every transcript
# this has produced and meta sections never are, so numbering is the honest discriminator.
# Anything that is not a numbered finding falls into the preceding one and is not checked.
SECTION_RE = re.compile(r"^\s{0,3}(?:#{2,4}\s+|\*\*)(?:Finding\s+)?\d+(?:[.):]|\s)", re.M)
# Markings inside a fenced block are quotation, not assertion. Counting them let a reply satisfy
# the gate by pasting the marking scheme into an example - the same "quoted it" bypass the strict
# literals were meant to close, one level down.
FENCE_RE = re.compile(r"^\s{0,3}```.*?^\s{0,3}```", re.M | re.S)
# Same reason, inline. A critique OF this project quotes `[V]` and `[I]` constantly while
# discussing the scheme, so a section whose only marking was a backticked mention counted as
# covered. Fences were stripped and inline spans were not, which is a distinction the model has
# no reason to respect.
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


def is_marked(content):
    """Does every numbered finding carry a [V]/[I] of its own, ignoring quoted text?

    Three versions of this were wrong in instructive ways. "At least one marking anywhere" let a
    single quoted [V] grant the whole reply the protocol's guarantee. A global count was no
    better, because markings clustered in the first finding still covered the rest. Requiring one
    per heading then rejected four of six real critiques, because headings include meta sections
    that have no claims to mark.

    So: split at numbered findings only, and read markings only outside code. A floor, not a
    proof - no code can count claims. A reply that runs its findings together as unnumbered prose
    presents as preamble and is not checked at all. It catches the accident it was built for, a
    critique that marks its first finding and then forgets, and it does not survive an adversary
    who is trying. The docs say exactly that.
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


# The transcript's [reasoning]/[findings] markers are for a human reading the file. Round 2 must
# never parse them, and three attempts proved why: the model reproduces any marker it is shown,
# and the source of this script is routinely pasted into briefs. First-match returned prose the
# model had quoted in its reasoning. Fence-skipping broke on a single unbalanced ``` and silently
# fell back to the whole transcript. Last-match was defeated by a critique that demonstrated the
# bug by writing the marker inside its own findings - it dropped 130k of 137k characters and
# reported success. There is no parse of model output that a model cannot break, so the findings
# are written to a sidecar at the moment they are known and read back from there.


def build_input(brief_path, sources, round2_path):
    parts = []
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
    parts.append(Path(brief_path).read_text())
    for s in sources:
        p = Path(s)
        if not p.is_file():
            die(f"--source {s}: no such file")
        lang = {"py": "python", "sh": "bash", "json": "json", "md": "markdown"}.get(
            p.suffix.lstrip("."), "")
        parts.append(f"\n---\n\n### SOURCE, pasted verbatim: `{p}`\n\n```{lang}\n"
                     f"{p.read_text()}\n```\n")
    text = "\n".join(parts)
    size = len(text.encode("utf-8"))
    if size > MAX_INPUT_BYTES:
        die(f"input is {size:,} bytes, over the {MAX_INPUT_BYTES:,} cap. Split the brief - "
            f"focused briefs have produced better findings than one large one anyway.")
    return text


def sse_chunks(key, system, user, timeout, effort):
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

    content, reasoning_chars, usage, in_reasoning = [], 0, None, False
    finish = None
    try:
        for chunk in sse_chunks(key, system, user, timeout, effort):
            if chunk.get("usage"):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices:
                continue                      # the usage-only final frame carries no choices
            if choices[0].get("finish_reason"):
                finish = choices[0]["finish_reason"]
            d = choices[0].get("delta") or {}
            # The model streams chain-of-thought on its own field. Show it, but it is
            # never the answer - a run can spend its whole budget here and return nothing.
            r = d.get("reasoning_content")
            if r:
                if not in_reasoning:
                    emit("\n[reasoning]\n")
                    in_reasoning = True
                reasoning_chars += len(r)
                emit(r)
                continue
            piece = d.get("content") or ""
            if piece and in_reasoning:
                emit("\n\n[findings]\n")
                in_reasoning = False
            if piece:
                emit(piece)
                content.append(piece)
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
        # Order matters, and it used to be wrong. emit() writes to the same fd whose failure may
        # be the reason we are here, so on an OSError it raised again and neither the close nor
        # the rename ran - while main() still told the user to go and read <out>.incomplete, a
        # file that was never created. Salvage first, cosmetics last, and never let the trailing
        # newline decide whether the partial gets a name.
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


def main():
    ap = argparse.ArgumentParser(description="Adversarial critique. Free-form, no schema.")
    ap.add_argument("brief", help="markdown file: what you want attacked, and the questions")
    ap.add_argument("--out", required=True, help="transcript file (appended)")
    ap.add_argument("--source", action="append", default=[], metavar="FILE",
                    help="paste a file verbatim into the brief; repeatable")
    ap.add_argument("--round2", metavar="TRANSCRIPT",
                    help="feed a previous transcript's findings back and ask if they were closed")
    ap.add_argument("--system", default=str(PROMPT_FILE),
                    help=f"review prose (default {PROMPT_FILE})")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds")
    ap.add_argument("--deep", action="store_true",
                    help=f"reason at {EFFORT_DEEP!r} instead of {EFFORT_DEFAULT!r}: roughly six "
                         f"times the wall clock and five times the cost, for a decision that "
                         f"earns it")
    ap.add_argument("--require-marking", action="store_true",
                    help="exit 5 unless every numbered finding carries its own [V]/[I]")
    args = ap.parse_args()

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
    system = Path(args.system).read_text()
    user = build_input(args.brief, args.source, args.round2)

    key = api_key()

    effort = EFFORT_DEEP if args.deep else EFFORT_DEFAULT
    print(f"critique: {MODEL}, effort {effort}, {len(user.encode()):,} bytes in"
          + (f", {len(args.source)} source file(s)" if args.source else "")
          + (", round 2" if args.round2 else ""))
    try:
        content, reasoning_chars, usage, partial = stream(
            key, system, user, out, args.timeout, effort)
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
    marked = is_marked(content)
    trailer = "" if marked else (
        "\n[unmarked] A numbered finding here carries no [V]/[I] of its own. Treat "
        "every factual claim "
        "in it as inferred and check it against source.\n")

    # Promotion is atomic: write the whole new content to a unique temp beside --out, then
    # rename. Appending in place meant a crash mid-write could leave --out holding half a
    # transcript. The temp name must be unique for the same reason the partial's is - a fixed
    # .promote let a second run truncate the first run's finished file before its rename, so
    # --out ended up with neither the old content nor the new one.
    # Every step below can raise OSError, and none of them used to be caught: a full disk gave a
    # traceback and Python's exit 1, which appears nowhere in the documented codes, and it could
    # land after os.replace had already promoted the file. Map it to 4 and say which side of the
    # rename it fell on, because that is the only thing the reader needs to know.
    try:
        existing = out.read_text() if out.exists() else ""
        fd, tmp_name = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".promote")
        with os.fdopen(fd, "w") as dst:
            dst.write(existing + partial.read_text() + trailer)
        os.chmod(tmp_name, 0o644)      # mkstemp gives 600; --out is a file the user reads
        os.replace(tmp_name, out)
    except OSError as e:
        die(f"the critique was received but could not be written: {e}\n"
            f"  {out} was NOT updated. The text is at {partial}, so nothing is lost.", code=4)
    try:
        partial.unlink()
    except OSError:
        pass                           # a stray temp is untidy, not a failure worth an exit code

    if not marked:
        print("critique: WARNING - a numbered finding carries no [V]/[I] of its own. "
              "Treat every factual claim in it as inferred.", file=sys.stderr)
        if args.require_marking:
            die(f"a numbered finding carries no [V]/[I] of its own, and --require-marking was "
                f"given. The critique is in {out}; no findings sidecar was written, so it cannot "
                f"be fed to --round2 unexamined.", code=5)

    # The findings, exactly as received, for --round2 to read back without parsing anything.
    # This is past the rename, so --out already holds the critique. Say so - a reader who is told
    # only "it failed" would re-run a critique they have already paid for and already have.
    try:
        findings_path(out).write_text(content)
    except OSError as e:
        die(f"the critique is in {out}, but its findings sidecar could not be written: {e}\n"
            f"  Nothing is lost. --round2 needs the sidecar, so re-run or copy the findings out "
            f"of {out} by hand.", code=4)
    print(f"critique: findings written to {out}")


if __name__ == "__main__":
    main()
