---
name: adversarial-critique
description: >-
  Run a design, plan, schema or finding past an adversarial critic from a different model family
  before committing to it. Use whenever asked to "pressure test", "stress test", "red team",
  "poke holes in", "challenge", "get a second opinion", "check my reasoning", "argue against
  this", or "discuss it with DeepSeek" — and reach for it unprompted before any hard-to-undo
  decision, a design nobody has argued with, or a plan about to be built. Also use to run a
  second round against findings from a first. Not the pre-flight gate that guards ExitPlanMode:
  that one rules four fixed checks and discards everything else. This has no schema and takes
  any form of pushback.
---

# Adversarial critique

`scripts/critique.py` sends a brief to `deepseek-reasoner`. Deliberately a different model
family from whatever produced the work — a flaw the generator cannot see is not a flaw the
critic passes.

Not `scripts/run_preflight.py`. That one is the gate on `ExitPlanMode`: four fixed checks, and
its `validate()` raises unless the reply carries exactly those ids, so any argument outside them
is discarded. Use it to pass a plan; use this to find out the plan is wrong.

```bash
python3 ~/.claude/scripts/critique.py BRIEF.md --out TRANSCRIPT.md --source FILE [--source ...]
python3 ~/.claude/scripts/critique.py BRIEF.md --out TRANSCRIPT.md --round2 PREVIOUS.md
```

Review prose lives in `~/.claude/critique-prompt.md`. Edit that, not the script.

## Writing the brief

1. **Paste the real source with `--source`.** Never describe code you can paste. Ruling on a
   description produces confident, wrong findings; ruling on source produces "the plan
   mischaracterises the code", which is the most valuable finding available.
2. **Say what you already accepted or rejected, and why.** Otherwise round two re-litigates
   settled ground.
3. **Ask numbered, specific questions.** "Attack this" returns generalities. "Construct a
   concrete bypass of X" returns a bypass.
4. **Name your own threat model and invite attack on it.** The framing is usually what is wrong.
5. **One subject per brief.** Focused briefs have beaten one large brief every time; a 30k-token
   brief produced weaker findings than four small ones.

## Reading the result

- **Judgement is good; facts are not.** Verify every factual claim against source before acting.
  It has invented an import that did not exist, and been right about the real hazard in the same
  paragraph.
- **Unmarked inference is the failure mode.** The prompt demands per-claim verified-vs-inferred
  marking. When a finding is not marked, treat it as inferred.
- **A finding that is wrong about your design can still be right about the system.** Check what
  it looked at, not just what it concluded.
- **Concessions are information.** It conceding a point it attacked in round one is worth more
  than a fresh finding.

## Rounds

Two, then stop. Round two runs `--round2` against the revision and rules one question: were the
findings closed, or papered over. A third round means the premise is wrong, not the wording.

Round two carries only the previous `[findings]`, never the reasoning — the script handles that.

## Failure modes to expect

- **Exit 3, empty answer.** It spent its whole budget in `reasoning_content` and returned
  nothing. Two of four calls did this in one session. Re-run; the same input succeeds on retry.
  Never read exit 3 as a verdict.
- **Exit 4** is the API; **exit 2** is your brief. Neither is a critique.
- **Never delegate a critique to a subagent** whose only report is its reply. Three subagent
  critiques were lost this way while their transcripts survived on disk. The transcript is the
  artifact.

## Afterwards

Findings that change a decision do not stay in a scratchpad — that directory is deleted with the
session. A rejection keeps its transcript, because the cheapest way to re-derive a rejected
proposal is to propose it again. See `~/.claude/decisions/`.
