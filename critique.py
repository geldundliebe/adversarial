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
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

MODEL = "deepseek-reasoner"
BASE_URL = "https://api.deepseek.com"
KEYCHAIN_SERVICE = "deepseek-api-key"
PROMPT_FILE = Path.home() / ".claude" / "critique-prompt.md"
LIVE_LOG = Path("/tmp/critique-live.log")
MAX_INPUT_BYTES = 400_000      # ~100k tokens; beyond this the call fails mid-run
DEFAULT_TIMEOUT = 900          # an unattended hang is a silent failure, so bound it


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
        die(f"no DEEPSEEK_API_KEY in the environment and none in Keychain service "
            f"{KEYCHAIN_SERVICE!r}.\n"
            f"  security add-generic-password -s {KEYCHAIN_SERVICE} -a $USER -w")


def findings_of(transcript_text):
    """The findings half of a previous transcript, for round 2. Reasoning is not fed back."""
    m = re.search(r"^\[findings\]\s*$(.*)", transcript_text, re.M | re.S)
    return (m.group(1) if m else transcript_text).strip()


def build_input(brief_path, sources, round2_path):
    parts = []
    if round2_path:
        prev = findings_of(Path(round2_path).read_text())
        if not prev:
            die(f"{round2_path} carries no findings to feed back")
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


def stream(client, system, user, out_path, timeout):
    """Return (content, reasoning_chars, usage). Transcript is written as it arrives."""
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0, stream=True, stream_options={"include_usage": True}, timeout=timeout,
    )
    out = open(out_path, "a")
    live = open(LIVE_LOG, "a")
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    for f in (out, live):
        f.write(f"\n===== {stamp} {MODEL} =====\n")

    def emit(t):
        print(t, end="", flush=True)
        for f in (out, live):
            f.write(t)
        out.flush()

    content, reasoning_chars, usage, in_reasoning = [], 0, None, False
    try:
        for chunk in resp:
            if getattr(chunk, "usage", None):
                usage = chunk.usage
            if not chunk.choices:
                continue
            d = chunk.choices[0].delta
            # deepseek-reasoner streams chain-of-thought on its own field. Show it, but it is
            # never the answer - a run can spend its whole budget here and return nothing.
            r = getattr(d, "reasoning_content", None)
            if r:
                if not in_reasoning:
                    emit("\n[reasoning]\n")
                    in_reasoning = True
                reasoning_chars += len(r)
                emit(r)
                continue
            piece = d.content or ""
            if piece and in_reasoning:
                emit("\n\n[findings]\n")
                in_reasoning = False
            if piece:
                emit(piece)
                content.append(piece)
    finally:
        emit("\n")
        out.close()
        live.close()
    return "".join(content), reasoning_chars, usage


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
    args = ap.parse_args()

    if not Path(args.brief).is_file():
        die(f"no such brief: {args.brief}")
    if not Path(args.system).is_file():
        die(f"no review prose at {args.system}")
    system = Path(args.system).read_text()
    user = build_input(args.brief, args.source, args.round2)

    from openai import OpenAI
    client = OpenAI(api_key=api_key(), base_url=BASE_URL)

    print(f"critique: {MODEL}, {len(user.encode()):,} bytes in"
          + (f", {len(args.source)} source file(s)" if args.source else "")
          + (", round 2" if args.round2 else ""))
    try:
        content, reasoning_chars, usage = stream(client, system, user, args.out, args.timeout)
    except Exception as e:
        die(f"the API call failed: {type(e).__name__}: {e}", code=4)

    if usage:
        print(f"critique: {usage.prompt_tokens} in / {usage.completion_tokens} out tokens")

    # The failure this exists to catch: a run that spends its whole budget in reasoning_content
    # and returns nothing. Two of four calls did this on 2026-08-29, and the harness of the day
    # wrote a transcript and exited 0, so three failures were reported as successes.
    if not content.strip():
        die(f"the model returned no answer - {reasoning_chars:,} characters of reasoning and "
            f"empty content. This is a transport failure, not a verdict. Re-run it; the same "
            f"input has succeeded on retry.", code=3)

    print(f"critique: findings written to {args.out}")


if __name__ == "__main__":
    main()
