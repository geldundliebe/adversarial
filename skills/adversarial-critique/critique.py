#!/usr/bin/env python3
"""Free-form adversarial critique by a different model family. The critic, not the gate.

    critique.py BRIEF.md --out TRANSCRIPT.md [--source FILE ...]
    critique.py BRIEF.md --out TRANSCRIPT.md --round2 PREVIOUS.md

Not to be confused with run_preflight.py, which is a GATE: that one rules four fixed checks and
its validate() raises unless the reply carries exactly those ids, so any argument outside them is
discarded by the schema. This has no schema, and nothing is discarded.

The vendor split is deliberate and load-bearing: the critic must not be the same model family as
whatever produced the work, so a flaw the generator cannot see is not a flaw the critic passes.

The review prose lives in ~/.claude/critique-prompt.md, not in this file, so rewriting the brief
is not a code change. That split exists because the prose was rewritten six times in three days
while the I/O below did not change once.

Writes the streamed transcript to --out. Exit codes are deliberately NOT the gate's: a transport
failure here must never be readable as an adversarial verdict.

Exit codes:  0 = a critique was produced      2 = usage or credential error
             3 = the model returned nothing   4 = the API failed or timed out
             5 = --require-marking, and the reply marked no claim verified or inferred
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

MODEL = "deepseek-reasoner"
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


# The prompt requires every claim to be marked verified or inferred, because an unmarked
# inference presented as fact is the failure that makes a critic worse than nothing. Nothing
# enforced that until now. This does not check whether a claim is TRUE - no code can - it checks
# that the reply followed the protocol the reader is told to rely on. Patterns are taken from
# real transcripts: [V], **[I]**, (V), and the spelled-out words.
MARKING_RE = re.compile(
    r"\*\*\[?[VIX]\]?\*\*|\[[VIX]\]|\([VIX]\)|\bverified\b|\binferred\b", re.I)


def is_marked(content):
    """Did the reply mark its claims at all? A short answer to a short brief often will not."""
    return bool(MARKING_RE.search(content))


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


def sse_chunks(key, system, user, timeout):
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


def stream(key, system, user, out_path, timeout):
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
    try:
        for chunk in sse_chunks(key, system, user, timeout):
            if chunk.get("usage"):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices:
                continue                      # the usage-only final frame carries no choices
            d = choices[0].get("delta") or {}
            # deepseek-reasoner streams chain-of-thought on its own field. Show it, but it is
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
    except BaseException:
        emit("\n")
        out.close()
        if live:
            live.close()
        broken = Path(str(out_path) + ".incomplete")
        partial.replace(broken)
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
    ap.add_argument("--require-marking", action="store_true",
                    help="exit 5 if the reply marks no claim verified or inferred")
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

    print(f"critique: {MODEL}, {len(user.encode()):,} bytes in"
          + (f", {len(args.source)} source file(s)" if args.source else "")
          + (", round 2" if args.round2 else ""))
    try:
        content, reasoning_chars, usage, partial = stream(key, system, user, out, args.timeout)
    except CredentialError as e:
        die(f"the API rejected the key: {e}\n"
            f"  Check DEEPSEEK_API_KEY, or the {KEYCHAIN_SERVICE!r} Keychain entry.")
    except Exception as e:
        die(f"the API call failed: {type(e).__name__}: {e}\n"
            f"  The partial transcript is at {str(out) + '.incomplete'} - it is NOT a verdict.",
            code=4)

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
        "\n[unmarked] This reply marked no claim verified or inferred. Treat every factual claim "
        "in it as inferred and check it against source.\n")

    # Promotion is atomic: write the whole new content to a unique temp beside --out, then
    # rename. Appending in place meant a crash mid-write could leave --out holding half a
    # transcript. The temp name must be unique for the same reason the partial's is - a fixed
    # .promote let a second run truncate the first run's finished file before its rename, so
    # --out ended up with neither the old content nor the new one.
    existing = out.read_text() if out.exists() else ""
    fd, tmp_name = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".promote")
    with os.fdopen(fd, "w") as dst:
        dst.write(existing + partial.read_text() + trailer)
    os.chmod(tmp_name, 0o644)          # mkstemp gives 600; --out is a file the user reads
    os.replace(tmp_name, out)
    partial.unlink()

    if not marked:
        print("critique: WARNING - no claim in this reply is marked verified or inferred. "
              "Treat every factual claim in it as inferred.", file=sys.stderr)
        if args.require_marking:
            die(f"the reply carries no verified/inferred markings, and --require-marking was "
                f"given. The critique is in {out}; no findings sidecar was written, so it cannot "
                f"be fed to --round2 unexamined.", code=5)

    # The findings, exactly as received, for --round2 to read back without parsing anything.
    findings_path(out).write_text(content)
    print(f"critique: findings written to {out}")


if __name__ == "__main__":
    main()
