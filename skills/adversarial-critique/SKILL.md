---
name: adversarial-critique
description: >-
  Send a design, plan, schema, or finding to an adversarial critic from a different model family
  before committing to it. Use whenever the user says "pressure test", "stress test", "red team",
  "poke holes in", "challenge this", "get a second opinion", "check my reasoning", or "argue
  against this" — and reach for it unprompted before any hard-to-undo decision, any design nobody
  has argued with, and any plan about to be built. Also use for a second round against findings
  from a first. It has no schema and accepts any form of pushback.
---

# Adversarial critique

## What it does

`critique.py`, in this skill's folder, sends a brief to `deepseek-reasoner` and writes the reply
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
CRITIQUE=~/.claude/skills/adversarial-critique/critique.py

python3 "$CRITIQUE" BRIEF.md --out round1.md --source thing_being_reviewed.py
python3 "$CRITIQUE" REVISED.md --out round2.md --round2 round1.md
```

If the skill was installed into a single project instead, the path is
`.claude/skills/adversarial-critique/critique.py` relative to that project's root.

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
were they closed, or papered over? Only the previous `[findings]` are fed back — the script
handles that. A third round means the premise is wrong, not the wording.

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

An exit code is never a verdict. Reading a transport failure as a ruling is the one outcome this
tool is built to prevent.

| exit | meaning |
|---|---|
| 0 | a critique was produced |
| 2 | the brief or the credentials — the critic never ran |
| 3 | the model spent its budget reasoning and returned nothing. Re-run it; the same input succeeds |
| 4 | the API failed, timed out, or the stream was truncated |

Do not delegate a critique to a subagent whose only report is its reply. Transcripts have survived
on disk while the critiques inside them were lost that way. Always `--out` to a file, then read the
file.

## Files in this skill

| file | why it exists |
|---|---|
| `SKILL.md` | this file — when to use the critic and how to read what comes back |
| `critique.py` | the tool. Python 3 standard library only, no packages to install |
| `critique-prompt.md` | the system prompt sent on every call. The actual product; edit this to change behaviour |
