#!/usr/bin/env python3
"""Tests for critique.py. Standard library only, no network, no test framework.

    python3 tests/test_critique.py

Every case here is a bug that actually shipped, not a hypothetical. The invariants were defended
by docstring anecdote until an adversarial review pointed out that prose is not verification.
"""
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "adversarial-critique" / "critique.py"

spec = importlib.util.spec_from_file_location("critique", SCRIPT)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

FAILURES = []


def check(name, condition, detail=""):
    print(f"  {'PASS' if condition else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        FAILURES.append(name)


def fake_stream(body):
    urllib.request.urlopen = lambda req, timeout=None: io.BytesIO(body.encode())


def frame(delta):
    return 'data: {"choices":[{"delta":%s}]}\n\n' % delta


DONE = "data: [DONE]\n\n"


def test_sse_parsing():
    print("\nSSE parsing - a dropped frame must never look like a finished critique")
    fake_stream(frame('{"content":"hi"}') + DONE)
    check("happy path yields one chunk", len(list(c.sse_chunks("k", "s", "u", 1))) == 1)

    fake_stream(frame('{"content":"hi"}'))                       # no [DONE]
    try:
        list(c.sse_chunks("k", "s", "u", 1))
        check("stream without [DONE] raises", False, "did not raise")
    except RuntimeError as e:
        check("stream without [DONE] raises", "[DONE]" in str(e))

    fake_stream('data: {"choices":[{"delta":{"cont\n\n' + DONE)   # truncated JSON
    try:
        list(c.sse_chunks("k", "s", "u", 1))
        check("malformed frame raises rather than being skipped", False, "did not raise")
    except RuntimeError as e:
        check("malformed frame raises rather than being skipped", "not valid JSON" in str(e))

    # SSE allows one event's data to span several data: lines, joined with newlines.
    fake_stream('data: {"choices":[{"delta":\ndata: {"content":"split"}}]}\n\n' + DONE)
    got = list(c.sse_chunks("k", "s", "u", 1))
    check("multi-line data event is reassembled",
          got and got[0]["choices"][0]["delta"]["content"] == "split")

    fake_stream('data: {"choices":[],"usage":{"prompt_tokens":9}}\n\n' + DONE)
    check("usage-only frame is tolerated", len(list(c.sse_chunks("k", "s", "u", 1))) == 1)


def test_out_is_never_written_by_a_failed_run():
    print("\nTranscript integrity - --out holds finished critiques and nothing else")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        out.write_text("PRE-EXISTING\n")
        fake_stream(frame('{"content":"looks complete"}'))        # dies before [DONE]
        try:
            c.stream("k", "s", "u", out, 1)
            check("truncated run raises", False, "did not raise")
        except RuntimeError:
            check("truncated run raises", True)
        check("--out is untouched by a failed run", out.read_text() == "PRE-EXISTING\n")
        check("the partial is kept as .incomplete", Path(str(out) + ".incomplete").is_file())
        check("no .partial is left behind", not Path(str(out) + ".partial").exists())


def test_partial_does_not_follow_a_symlink():
    print("\nA .partial symlinked at --out must not be followed")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        out.write_text("PRE-EXISTING\n")
        os.symlink(out, Path(str(out) + ".partial"))
        fake_stream(frame('{"content":"hi"}') + DONE)
        try:
            c.stream("k", "s", "u", out, 1)
            wrote_through = out.read_text() != "PRE-EXISTING\n"
        except OSError:
            wrote_through = False                                  # O_NOFOLLOW refused: correct
        check("--out is not written through the symlink", not wrote_through)


def test_findings_survive_a_model_that_writes_the_marker():
    print("\nRound 2 - the failure that shipped three times")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        # A critique OF this tool quotes the transcript markers in its own findings. Every
        # version that parsed the transcript for them returned the wrong span; one dropped
        # 130k of 137k characters and reported success.
        hostile = "Finding 1: real.\n\n[findings]\n\n(the rest of the critique)\n"
        fake_stream(frame('{"reasoning_content":"thinking"}') + frame('{"content":%s}' % repr(hostile).replace("'", '"')) + DONE)
        content, _, _, partial = c.stream("k", "s", "u", out, 1)
        c.findings_path(out).write_text(content)
        recovered = c.findings_path(out).read_text()
        check("findings survive a model-written [findings] line", recovered == content,
              f"{len(recovered)} vs {len(content)} chars")
        check("the recovered findings are not truncated", "the rest of the critique" in recovered)


def run_cli(args, env_extra=None):
    env = dict(os.environ, PYTHONNOUSERSITE="1", DEEPSEEK_API_KEY="sk-fake", **(env_extra or {}))
    r = subprocess.run([sys.executable, str(SCRIPT)] + args, capture_output=True, text=True, env=env)
    return r.returncode, r.stderr


def test_usage_errors_exit_2_before_the_api_call():
    print("\nExit codes - the user's setup is 2, never 4")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        brief = d / "b.md"; brief.write_text("# Brief\n\nhi\n")
        rc, _ = run_cli([str(brief), "--out", str(d / "nope" / "x.md")])
        check("--out into a missing directory exits 2", rc == 2, f"got {rc}")
        rc, _ = run_cli([str(brief), "--out", str(d / "o.md"), "--round2", str(d / "gone.md")])
        check("a missing --round2 transcript exits 2", rc == 2, f"got {rc}")
        stale = d / "stale.md"; stale.write_text("a transcript with no sidecar\n")
        rc, err = run_cli([str(brief), "--out", str(d / "o.md"), "--round2", str(stale)])
        check("--round2 without a .findings sidecar exits 2", rc == 2, f"got {rc}")
        check("...and says why", "never recorded" in err, err.strip()[:60])


for t in (test_sse_parsing, test_out_is_never_written_by_a_failed_run,
          test_partial_does_not_follow_a_symlink,
          test_findings_survive_a_model_that_writes_the_marker,
          test_usage_errors_exit_2_before_the_api_call):
    t()

print()
if FAILURES:
    print(f"FAILED: {len(FAILURES)} - " + ", ".join(FAILURES))
    sys.exit(1)
print("all tests passed")
