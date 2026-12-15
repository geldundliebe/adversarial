#!/usr/bin/env python3
"""Tests for critique.py. Standard library only, no network, no test framework.

    python3 tests/test_critique.py

Every case here is a bug that actually shipped, not a hypothetical. The invariants were defended
by docstring anecdote until an adversarial review pointed out that prose is not verification.
"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "adversarial" / "critique.py"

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
    check("happy path yields one chunk", len(list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))) == 1)

    fake_stream(frame('{"content":"hi"}'))                       # no [DONE]
    try:
        list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))
        check("stream without [DONE] raises", False, "did not raise")
    except RuntimeError as e:
        check("stream without [DONE] raises", "[DONE]" in str(e))

    fake_stream('data: {"choices":[{"delta":{"cont\n\n' + DONE)   # truncated JSON
    try:
        list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))
        check("malformed frame raises rather than being skipped", False, "did not raise")
    except RuntimeError as e:
        check("malformed frame raises rather than being skipped", "not valid JSON" in str(e))

    # SSE allows one event's data to span several data: lines, joined with newlines.
    fake_stream('data: {"choices":[{"delta":\ndata: {"content":"split"}}]}\n\n' + DONE)
    got = list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))
    check("multi-line data event is reassembled",
          got and got[0]["choices"][0]["delta"]["content"] == "split")

    fake_stream('data: {"choices":[],"usage":{"prompt_tokens":9}}\n\n' + DONE)
    check("usage-only frame is tolerated", len(list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))) == 1)


def test_out_is_never_written_by_a_failed_run():
    print("\nTranscript integrity - --out holds finished critiques and nothing else")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        out.write_text("PRE-EXISTING\n")
        fake_stream(frame('{"content":"looks complete"}'))        # dies before [DONE]
        try:
            c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
            check("truncated run raises", False, "did not raise")
        except RuntimeError:
            check("truncated run raises", True)
        check("--out is untouched by a failed run", out.read_text() == "PRE-EXISTING\n")
        check("the partial is kept as .incomplete", Path(str(out) + ".incomplete").is_file())
        check("no .partial is left behind", not list(Path(d).glob("*.partial")))


def test_temp_files_are_unique_and_unhijackable():
    print("\nTemp names - a fixed one let concurrent runs corrupt --out")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        out.write_text("PRE-EXISTING\n")
        # A planted file at the old fixed name must simply be ignored, not written through.
        os.symlink(out, Path(str(out) + ".partial"))
        fake_stream(frame('{"content":"hi [V]"}') + DONE)
        _, _, _, first = c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
        check("--out is untouched by a planted .partial symlink",
              out.read_text() == "PRE-EXISTING\n")
        fake_stream(frame('{"content":"hi again [V]"}') + DONE)
        _, _, _, second = c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
        check("each run gets its own partial", first != second, f"{first.name} vs {second.name}")
        check("the partial is not the guessable name",
              first.name != "round1.md.partial" and second.name != "round1.md.partial")


def test_findings_survive_a_model_that_writes_the_marker():
    print("\nRound 2 - the failure that shipped three times")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "round1.md"
        # A critique OF this tool quotes the transcript markers in its own findings. Every
        # version that parsed the transcript for them returned the wrong span; one dropped
        # 130k of 137k characters and reported success.
        hostile = "Finding 1: real.\n\n[findings]\n\n(the rest of the critique)\n"
        fake_stream(frame('{"reasoning_content":"thinking"}') + frame('{"content":%s}' % repr(hostile).replace("'", '"')) + DONE)
        content, _, _, partial = c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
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


def run_main(argv, body):
    """Drive main() in-process against a faked stream. Returns (exit_code, ...)."""
    fake_stream(body)
    os.environ["DEEPSEEK_API_KEY"] = "sk-fake"
    old_argv = sys.argv
    sys.argv = ["critique.py"] + argv
    try:
        c.main()
        return 0
    except SystemExit as e:
        return e.code or 0
    finally:
        sys.argv = old_argv


def test_marking_detection():
    print("\nMarking - the gate must be fail-CLOSED, which it was not")
    # The prompt now mandates the literal [V] and [I] and nothing else, so these are the only
    # forms that count. The earlier regex also took bold, (V), [X] and the bare words anywhere
    # in the reply, and that is what made it fail-open.
    for token in ("[V]", "[I]"):
        check(f"{token} counts as a marking", c.is_marked(f"a claim {token} and prose"))
    check("plain prose is unmarked", not c.is_marked("This is wrong because the loop exits early."))

    # Every one of these passed the old gate. They are the bug, stated as cases.
    check("a reply that says it verified nothing does not pass",
          not c.is_marked("I have not verified any claim, and I inferred nothing from the source."))
    check("merely quoting the scheme does not pass",
          not c.is_marked('The convention is to write "verified" beside each claim.'))
    check("[X] is not a marking - the prompt defines no third category",
          not c.is_marked("the caller is unreachable [X]"))
    check("(V) is not a marking - the literal is bracketed, not parenthesised",
          not c.is_marked("a claim (V) and another (I)"))
    # Bold wrapping is fine: **[V]** still contains the literal, and rejecting it would be the
    # same false-negative overreach that widened this regex in the first place.
    check("bold around the literal still counts", c.is_marked("a claim **[V]**"))

    # Coverage: one stray marking must not cover a reply full of unmarked findings.
    many = "\n".join(f"### Finding {i}\n\nsome prose" for i in range(1, 6))
    check("one marking does not cover five findings", not c.is_marked(many + "\n\n[V]"))
    check("one marking per finding passes",
          c.is_marked("\n".join(f"### Finding {i}\n\nprose [V]" for i in range(1, 6))))
    check("an unheaded short answer still passes on a single marking",
          c.is_marked("Short answer, one claim [I]."))

    # A global count was the second broken version: eight markings clustered in the first
    # finding covered eight findings. Coverage is per section, not in aggregate.
    clustered = ("### 1. One\n\n[V] [V] [V] [V]\n\n### 2. Two\n\nunmarked prose\n"
                 "\n### 3. Three\n\nmore")
    check("markings clustered in one finding do not cover the others", not c.is_marked(clustered))

    # The real critique that broke the first version: findings numbered in bold, no headings at
    # all, so the section count came back 0 and the check collapsed to "at least one marking".
    bold = "**1. First finding.**\n\nprose [V]\n\n**2. Second finding.**\n\nunmarked prose"
    check("bold-numbered findings count as sections", not c.is_marked(bold))
    check("...and pass when each carries its own marking",
          c.is_marked(bold.replace("unmarked prose", "prose [I]")))

    # Markings inside a fence are quotation, not assertion - the "quoted the scheme" bypass
    # one level down from the bare words.
    fenced = "### One\n\nprose\n\n```\nMark each claim [V] or [I].\n```\n"
    check("markings inside a code fence do not count", not c.is_marked(fenced))

    # Only numbered findings are things that can be marked. Requiring a marking from every
    # heading rejected four of six real critiques: from bare containers, from the intro sentence
    # a model writes under "## Findings", and from meta sections that have no claims at all.
    container = "## Findings\n\n### 1. First\n\nprose [V]\n\n### 2. Second\n\nprose [I]"
    check("an empty container heading needs no marking", c.is_marked(container))
    check("an intro sentence before the first finding needs no marking",
          c.is_marked("## Findings\n\nI analyzed the source.\n\n### 1. First\n\n[V]"))
    for meta in ("## Priority order", "## Concessions", "## What I could not rule on"):
        check(f'"{meta}" is not a finding and needs no marking',
              c.is_marked(f"### 1. First\n\nprose [V]\n\n{meta}\n\nunmarked summary prose"))

    # A critique OF this project quotes the scheme constantly while discussing it, so an inline
    # backticked mention must not count as coverage any more than a fenced one does.
    quoted = "### 1. A finding\n\nThe old regex accepted `[V]`, `[I]` and `[X]` alike."
    check("an inline backticked marking is not coverage", not c.is_marked(quoted))
    check("...but a real marking beside a quoted one still counts",
          c.is_marked(quoted + " [V]"))


def test_model_level_truncation_is_not_a_finished_critique():
    """A reply cut off at the token limit still ends with a well-formed [DONE], so every
    transport check passes and the result has the exact shape of a finished critique. The only
    signal is finish_reason, and nothing read it until an adversarial review pointed it out."""
    print("\nTruncation - finish_reason is the only signal that the model stopped unwillingly")
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "r.md"

        fake_stream('data: {"choices":[{"delta":{"content":"cut off here"},'
                    '"finish_reason":"length"}]}\n\n' + DONE)
        try:
            c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
            check("finish_reason=length raises", False, "did not raise")
        except RuntimeError as e:
            check("finish_reason=length raises", "truncated" in str(e))
        check("--out is untouched by a truncated reply", not out.exists())
        # The salvaged text is raw: the trailing newline is now a stdout cosmetic, deliberately
        # not written to the file, because it used to be emitted before the rename and could
        # take the rename down with it on an OSError.
        check("the partial is kept as .incomplete",
              Path(str(out) + ".incomplete").read_text().endswith("cut off here"))

        Path(str(out) + ".incomplete").unlink()
        fake_stream('data: {"choices":[{"delta":{"content":"all of it"},'
                    '"finish_reason":"stop"}]}\n\n' + DONE)
        content, _, _, partial = c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
        check("finish_reason=stop is a normal completion", content == "all of it")
        partial.unlink()

        fake_stream(frame('{"content":"no finish_reason at all"}') + DONE)
        content, _, _, partial = c.stream("k", "s", "u", out, 1, c.EFFORT_DEFAULT)
        check("an absent finish_reason is not treated as truncation",
              content == "no finish_reason at all")
        partial.unlink()


def test_unmarked_reply_is_visible_and_gateable():
    print("\nAn unmarked reply must be visible in the artifact, and gateable")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        brief = d / "b.md"; brief.write_text("# Brief\n\nhi\n")
        out = d / "r.md"
        unmarked = frame('{"content":"It is fine."}') + DONE
        rc = run_main([str(brief), "--out", str(out)], unmarked)
        check("an unmarked reply still exits 0 by default", rc == 0, f"got {rc}")
        check("the transcript carries an [unmarked] notice", "[unmarked]" in out.read_text())
        check("a sidecar is still written", c.findings_path(out).is_file())

        out2 = d / "r2.md"
        rc = run_main([str(brief), "--out", str(out2), "--require-marking"], unmarked)
        check("--require-marking exits 5", rc == 5, f"got {rc}")
        check("...and still writes the sidecar, so --rebind and round 2 can use it",
              c.findings_path(out2).is_file())
        check("...but keeps the critique for a human to read", "It is fine." in out2.read_text())

        out3 = d / "r3.md"
        rc = run_main([str(brief), "--out", str(out3), "--require-marking"],
                      frame('{"content":"The loop exits early. [V]"}') + DONE)
        check("a marked reply passes --require-marking", rc == 0, f"got {rc}")


def test_taken_out_is_refused():
    print("\nA taken --out - the script never appends, so it must refuse and touch nothing")
    real = c.stream
    for before in ("ROUND ONE\n", ""):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            brief = d / "b.md"; brief.write_text("# Brief\n\nhi\n")
            out = d / "r.md"; out.write_text(before)
            calls = []
            c.stream = lambda *a, **k: calls.append(1) or real(*a, **k)
            try:
                rc = run_main([str(brief), "--out", str(out)],
                              frame('{"content":"round two [V]"}') + DONE)
            finally:
                c.stream = real
            label = "a taken" if before else "an empty"
            check(f"{label} --out exits 2", rc == 2, rc)
            check("...before the API is called", not calls)
            check("...and is left exactly as it was", out.read_text() == before)
            check("...with nothing else left in the directory",
                  sorted(p.name for p in d.iterdir()) == ["b.md", "r.md"])
    # A fresh --out still works, and a successful run leaves no temp behind.
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        brief = d / "b.md"; brief.write_text("# Brief\n\nhi\n")
        out = d / "r.md"
        rc = run_main([str(brief), "--out", str(out)],
                      frame('{"content":"round two [V]"}') + DONE)
        check("a fresh --out is written", rc == 0 and "round two [V]" in out.read_text(), rc)
        check("...leaving no .partial or .promote behind",
              sorted(p.name for p in d.iterdir()) == ["b.md", "r.md", "r.md.findings"])


def test_backticked_markings_are_named():
    """Two real runs wrote every marking as `[V]` and hit exit 5 with no hint why. The gate stays
    closed - a backticked marking is a quotation - but the error must say what to fix."""
    print("\nBackticked markings - the gate stays closed, and the error says why")
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        brief = d / "b.md"; brief.write_text("# Brief\n\nhi\n")
        body = frame(json.dumps({"content": "## 1. `[V]` one\n\n## 2. `[I]` two\n"})) + DONE
        err = io.StringIO()
        old, sys.stderr = sys.stderr, err
        try:
            rc = run_main([str(brief), "--out", str(d / "r.md"), "--require-marking"], body)
        finally:
            sys.stderr = old
        check("an all-backticked critique exits 5", rc == 5, f"got {rc}")
        check("...and the error names the backticks",
              "2 markings were inside backticks" in err.getvalue(), err.getvalue()[-160:])


def test_request_carries_the_effort_it_was_given():
    """The five-minute default was invisible: nothing in the body named an effort, so DeepSeek
    applied its own "high" and no reader of this file could have seen it. Assert on the bytes
    actually posted, because a constant that never reaches the wire is the bug that shipped."""
    print("\nRequest body - the effort must reach the wire, not just the module")
    sent = {}

    def capture(req, timeout=None):
        sent["body"] = json.loads(req.data.decode())
        return io.BytesIO((frame('{"content":"hi"}') + DONE).encode())

    urllib.request.urlopen = capture

    list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEFAULT))
    check("default effort is sent explicitly",
          sent["body"].get("reasoning_effort") == c.EFFORT_DEFAULT,
          repr(sent["body"].get("reasoning_effort")))
    check("the default is the fast one, not the model's own",
          c.EFFORT_DEFAULT == "low", c.EFFORT_DEFAULT)

    list(c.sse_chunks("k", "s", "u", 1, c.EFFORT_DEEP))
    check("--deep's effort is sent instead",
          sent["body"].get("reasoning_effort") == c.EFFORT_DEEP,
          repr(sent["body"].get("reasoning_effort")))

    check("the model name is one GET /models still lists",
          c.MODEL in ("deepseek-v4-flash", "deepseek-v4-pro"), c.MODEL)


def test_preflight_marker_mid_run_keeps_the_binding():
    """2026-11-09: a plan's pre-flight appended its pass marker while the critique ran. The raw
    digest saw a change, dropped the plan's source-sha256 line, and the gate refused a plan whose
    content the critic had read in full. A real edit mid-run must still drop it."""
    print("\nGate binding - a pre-flight marker is not an edit")
    for label, mutate, want in (
            ("marker appended", "\n<!-- preflight: pass sha256=" + "0" * 64 + " -->\n", True),
            ("content edited", "\nA new step nobody reviewed.\n", False)):
        with tempfile.TemporaryDirectory() as d:
            brief, plan, out = Path(d) / "brief.md", Path(d) / "plan.md", Path(d) / "r1.md"
            brief.write_text("Attack the plan.\n")
            plan.write_text("# Plan\n\nStep 1: do the thing.\n")
            launch = c.plan_sha256(plan.read_text())

            def mid_run(req, timeout=None, _plan=plan, _mutate=mutate):
                with open(_plan, "a") as f:
                    f.write(_mutate)
                return io.BytesIO((frame('{"content":"1. Finding. [V]"}') + DONE).encode())

            urllib.request.urlopen = mid_run
            os.environ["DEEPSEEK_API_KEY"] = "sk-fake"
            sys.argv = ["critique.py", str(brief), "--out", str(out), "--source", str(plan)]
            try:
                c.main()
            except SystemExit as e:
                check(f"{label}: main finishes", not e.code, f"exit {e.code}")
            side = c.findings_path(out).read_text() if c.findings_path(out).is_file() else ""
            check(f"{label}: binding {'kept' if want else 'dropped'}",
                  (f"source-sha256: {launch}" in side) == want, side[-200:])


def test_volatile_sections_do_not_move_the_plan_hash():
    """Folding a critique's own findings into Blindspots or Context re-armed the gate and forced
    another round (five projects, 2026-11-12..14). The step and verification stay hashed."""
    print("\nGate binding - volatile sections")
    base = "## Context\nwhy\n## First step\nedit the hash\n## Blindspots\n- none\n"
    h = c.plan_sha256(base)
    check("blindspots edit keeps the hash", c.plan_sha256(base.replace("- none", "- none; note")) == h)
    check("context edit keeps the hash", c.plan_sha256(base.replace("why", "other why")) == h)
    check("step edit moves the hash", c.plan_sha256(base.replace("edit the hash", "edit more")) != h)
    after = base + "# Verification\nrun x\n"   # a level-1 heading after Blindspots ends the skipped section
    check("a section after Blindspots stays hashed", c.plan_sha256(after) != c.plan_sha256(after.replace("run x", "run y")))
    fenced = "## First step\n```\n## Context\nquoted\n```\n"   # a heading quoted in a code fence is content
    check("a fenced heading skips nothing", c.plan_sha256(fenced) != c.plan_sha256(fenced.replace("quoted", "other")))


for t in (test_sse_parsing, test_out_is_never_written_by_a_failed_run,
          test_temp_files_are_unique_and_unhijackable,
          test_findings_survive_a_model_that_writes_the_marker,
          test_usage_errors_exit_2_before_the_api_call,
          test_marking_detection, test_unmarked_reply_is_visible_and_gateable,
          test_taken_out_is_refused, test_backticked_markings_are_named,
          test_request_carries_the_effort_it_was_given,
          test_model_level_truncation_is_not_a_finished_critique,
          test_preflight_marker_mid_run_keeps_the_binding,
          test_volatile_sections_do_not_move_the_plan_hash):
    t()

print()
if FAILURES:
    print(f"FAILED: {len(FAILURES)} - " + ", ".join(FAILURES))
    sys.exit(1)
print("all tests passed")
