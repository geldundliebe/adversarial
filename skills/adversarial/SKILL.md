---
name: adversarial
description: >-
  Send a design, plan, schema, or finding to an adversarial critic from a different model family
  before committing to it. The bare word "adversarial" is itself the trigger — "adversarial",
  "run adversarial", "adversarial this", "adversarial review", "go adversarial on this" — treat
  that word alone as a direct request for this skill, needing no other phrasing. Also use when
  the user says "pressure test", "stress test", "red team", "poke holes in", "challenge this",
  "critique this", "sanity check this", "what's wrong with this", "get a second opinion", "check
  my reasoning", or "argue against this" — and reach for it unprompted before a decision that is
  expensive to reverse and not already settled by tests: a schema about to be created, a
  migration about to run, an architecture about to be committed to. Also use for a second round
  against findings from a first. Do not use it for a typo, a rename, a formatting change, a
  routine refactor, or anything an existing test already proves — those cost minutes and prove
  nothing. It has no schema and accepts any form of pushback.
---

# Adversarial critique

## What it does

`critique.py`, in this skill's folder, sends a brief to `deepseek-v4-flash` and writes the reply
to a transcript file. The reply is not an approval — the prompt instructs the model to find the
reasons the work is wrong.

## Why a different model family

A model reviewing its own output shares its own blind spots. A flaw the generator cannot see is
not a flaw it will catch. Claude writes the work, DeepSeek attacks it, and the disagreement is
what makes the exercise worth running.

## When to use it

Before anything expensive to reverse: a schema about to be created, a plan about to be executed,
an architecture about to be committed to, a finding about to be acted on. Cheap to run, and the
cost of skipping it is paid later.

Do not use it to check a typo, a rename, or anything a test already proves.

## How to run it

The script is not on `PATH`, and the working directory is the user's project rather than the
skill folder, so invoke it by full path:

```bash
CRITIQUE=~/.claude/skills/adversarial/critique.py

python3 "$CRITIQUE" BRIEF.md --out round1.md --source thing_being_reviewed.py
python3 "$CRITIQUE" REVISED.md --out round2.md --round2 round1.md
```

Add `--require-marking` to refuse a reply in which any numbered finding carries no `[V]`/`[I]`
of its own. Worth using
whenever the findings will be acted on rather than read: it withholds the sidecar, so an unmarked
critique cannot reach round two without someone looking at it.

A run takes one to two minutes — 83s end-to-end with a 400-line file pasted. `--deep` reasons
harder — about five and a half minutes and five
times the cost — and is worth reaching for on a decision that cannot be walked back. Measured on
one brief, `--deep` spent 98% of its output budget thinking and returned a *shorter* critique
than the default did, and both found the same top-severity bug. Reach for it because the decision
is expensive, not because you want a better answer; depth here buys terser prose more reliably
than it buys extra findings.

Tell the user roughly how long the run will take before starting one, and do not treat a minute
of silence as a hang.

If the skill was installed into a single project instead, the path is
`.claude/skills/adversarial/critique.py` relative to that project's root.

The review prose lives in `critique-prompt.md` beside the script. Change the prose there; the
script only moves bytes.

### Writing the brief

The brief decides the quality of the result far more than the model does.

1. **Paste the real source with `--source`, never describe it.** Ruling on a description produces
   confident, wrong findings. Ruling on source produces "the plan mischaracterises the code",
   which is the most valuable finding available.
2. **State what was already decided and why.** Otherwise round two re-argues settled ground.
3. **Ask numbered, specific questions.** "Attack this" returns generalities. "Construct a concrete
   bypass of X" returns a bypass.
4. **Name the threat model and invite attack on it.** The framing is usually what is wrong.
5. **One subject per brief.** Focused briefs beat one large brief; a 30k-token brief produced
   weaker findings than four small ones did.

### Two rounds, then stop

Round two sends the revision back with the previous findings attached and rules on one question:
were they closed, or papered over? A third round means the premise is wrong, not the wording.

A successful run writes `<out>.findings` beside the transcript, holding the findings verbatim.
`--round2` reads that file, never the transcript, so the reasoning is never fed back. Pass the
round-one `--out` path and the sidecar is found automatically; if it is missing, round one did not
succeed, and the script refuses rather than guessing.

A round one that came back unmarked (warning printed, or exit 5 under `--require-marking`) has no
sidecar — and if a round two is coming, that absence surfaces at the worst moment: after the
revision is written, when the context that could judge the findings is gone (it did, twice,
2026-10-01). Settle it immediately, while the transcript is fresh: re-run round one, or extract
the findings section into `<out>.findings` by hand and treat every claim in it as inferred.

## Reading the result

- **Judgement is good; facts are not.** Verify every factual claim against source before acting on
  it. The critic has invented an import that did not exist while being right about the real hazard
  in the same paragraph.
- **Unmarked inference is the failure mode.** The prompt requires each claim to be marked verified
  or inferred. Treat an unmarked claim as inferred.
- **A finding that is wrong about the design can still be right about the system.** Check what it
  looked at, not only what it concluded.
- **Concessions carry information.** A point conceded in round two is worth more than a fresh one.

## When it fails

Two failure modes, and only one of them is the code's to catch.

**A transport failure read as a verdict.** This one is defended in code: a run that dies mid-reply
leaves `<out>.incomplete` and never writes `--out`, so a broken stream cannot be mistaken for a
finished critique. An exit code is never a ruling.

**A confident, exit-0 finding that is simply wrong.** The script cannot tell a real bug from an
invented one, so exit 0 means a reply arrived, not that it is true. This is the more dangerous of
the two, and the defence is the reading discipline below.

What the code can do, and now does, is check that the reply followed the protocol that discipline
depends on. A reply with any numbered finding lacking its own `[V]`/`[I]` prints a warning and carries an
`[unmarked]` notice in its own transcript, so a reader who finds the file later still sees it.
`--require-marking` turns that into exit 5 and withholds the findings sidecar, so an unmarked
critique cannot be fed to `--round2` without someone looking at it first. Short answers to short
briefs are often legitimately unmarked, which is why it warns by default rather than failing.

| exit | meaning |
|---|---|
| 0 | a critique was produced |
| 2 | the brief or the credentials — the critic never ran |
| 3 | the model spent its budget reasoning and returned nothing. Re-run it; the same input succeeds |
| 4 | the API failed, timed out, or the stream was truncated |
| 5 | `--require-marking` was given and some numbered finding carries no `[V]`/`[I]` of its own |

A failed run never writes `--out`. Its partial transcript is left at `<out>.incomplete` instead.

Set `CRITIQUE_LIVE_LOG=/path/to/log` to watch a run with `tail -f`. It is off by default because
everything `--source` pastes would be written there.

Do not delegate a critique to a subagent whose only report is its reply. Transcripts have survived
on disk while the critiques inside them were lost that way. Always `--out` to a file, then read the
file.

## Files in this skill

| file | why it exists |
|---|---|
| `SKILL.md` | this file — when to use the critic and how to read what comes back |
| `critique.py` | the tool. Python 3 standard library only, no packages to install |
| `critique-prompt.md` | the system prompt sent on every call. The actual product; edit this to change behaviour |

A run also produces `<out>.findings` — the findings verbatim, which is what `--round2` reads.
