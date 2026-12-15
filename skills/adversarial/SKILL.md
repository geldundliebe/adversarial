---
name: adversarial
description: >-
  Send an analysis, design, concept, implementation plan, schema or finding to an adversarial
  critic from a different model family before committing to it. The bare word "adversarial" is
  itself the trigger — "adversarial", "run adversarial", "adversarial this", "adversarial
  review", "go adversarial on this" — treat that word alone as a direct request for this skill,
  needing no other phrasing. Also use when the user says "pressure test", "stress test", "red
  team", "poke holes in", "challenge this", "critique this", "sanity check this", "what's wrong
  with this", "get a second opinion", "check my reasoning", or "argue against this". "Adversarial
  yourself" or "blindspots yourself" asks for an inline self-critique and does not run the critic.
  Reach for it
  unprompted, by default, whenever an analysis, a design or concept, or an implementation plan is
  about to be handed over or acted on — not only before a decision that is expensive to reverse,
  though those too: a schema about to be created, a migration about to run, an architecture about
  to be committed to. Also use for a second round against findings from a first. Do not use it
  for a typo, a rename, a formatting change, a routine refactor, or anything an existing test
  already proves — those cost minutes and prove nothing. It has no schema and accepts any form of
  pushback. For a research file, stream or corpus (claims, cited sources, evidence tiers,
  recommendations) run it with `--mode research` — "adversarial the research", "attack the
  sources", "find the blindspots".
---

# Adversarial critique

Run the rounds you planned before the work goes live. A review by a model from the author's own family is no substitute for this critic, which comes from a different one.

## What it does

`critique.py`, in this skill's folder, sends a brief to `deepseek-v4-flash` and writes the reply
to a transcript file. The reply is not an approval — the prompt instructs the model to find the
reasons the work is wrong. `deepseek-v4-flash` is DeepSeek's live name; the old `deepseek-reasoner`
alias was retired 2026-07-24 and is off `GET /models`. A sudden exit 2 across every brief means the
name died, not the key — `MODEL` at the top of the script is the one line to change.

Only files under `skills/`, `hooks/`, `scripts/` and the root `CLAUDE.md` of `~/.claude` may be sent
(`--source`, `--system`): `projects/`, `state/`, transcripts and the rest of `~/.claude` are refused with
exit 2 before anything is sent. Files outside `~/.claude` are not restricted.

## How to run it

The script is not on `PATH`, and the working directory is the user's project rather than the
skill folder, so invoke it by full path:

```bash
CRITIQUE=~/.claude/skills/adversarial/critique.py

python3 "$CRITIQUE" BRIEF.md --out round1.md --source thing_being_reviewed.py
python3 "$CRITIQUE" REVISED.md --out round2.md --round2 round1.md
```

`--out` must be a new path (the script refuses a taken one). A `[source-changed]` stamp means the
critique reviewed the launch copy of that file — re-run before acting.

A plan in `~/.claude/plans/` goes in as the brief. A plan (the brief or a `--source` carrying the `<!-- project: ... -->` line) runs `scripts/run_preflight.py --check` first; if it fails the run exits 2 with the failures and spends no tokens, since a fix made after the critique changes the plan's sha and costs a second paid critique. `--mode research` and `--worker` skip it.

Add `--require-marking` to refuse a reply in which any numbered finding carries no `[V]`/`[I]`
of its own. Worth using
whenever the findings will be acted on rather than read: it exits 5 and writes the sidecar flagged
`[unmarked]`, so round two sees every claim as inferred.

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
6. **A first round attacks the route, not the rulebook.** Send how the plan reaches its aim; leave
   skill and rule text out, so the critic judges the approach rather than compliance (owner, new-method R3).

### One marked round binds a plan

A plan's first marked round binds it: fix or waive each finding in the plan, then bind the edited plan with no model call: `critique.py --rebind ROUND_OUT PLAN` (needs a marked sidecar from any round; repeatable, each logged). A second round is optional; it sends the revision back with the previous findings attached and rules on one question: were they closed, or papered over? A third round means the premise is wrong, not the wording.

A successful run writes `<out>.findings` beside the transcript, holding the findings verbatim, then ending with `brief-sha256:` / `source-sha256:` lines that a gate hook can use to bind a critique to the plan it reviewed.
`--round2` reads that file, never the transcript, so the reasoning is never fed back. Pass the
round-one `--out` path and the sidecar is found automatically; if it is missing, round one did not
succeed, and the script refuses rather than guessing.

A round one that came back unmarked (warning printed, or exit 5 under `--require-marking`) writes its
sidecar flagged `[unmarked]`; `--round2` and `--rebind` accept it, and every claim in it counts as
inferred. Settle it while the transcript is fresh: re-run round one to a new `--out` path if the
findings must be verified.

## Research mode

`--mode research` swaps in `critique-prompt-research.md`: it attacks a research deliverable
instead of a design. Use it when the thing under review is claims-with-sources — a stream, topic
or README of findings — and the question is "what does this not look at, what contradicts what,
and what is claimed beyond its evidence".

- **Paste the research file with `--source`, and the cited sources it hangs on if they fit.** The
  critic checks claim against cited text; a source it cannot see is a "cannot rule", never a pass.
- **Put owner rulings in the brief under `## SETTLED RULINGS`**, verbatim, with the recency and
  source-rank rules. The prompt treats them as inputs; without them the critic re-argues them.
- **Ask for blindspots and contradictions by number**, then claim-vs-source for the three
  riskiest claims. Do not ask it to find "everything".
- **Use `--require-marking` always.** Research replies drifted unmarked twice; here every `[V]`
  must also quote the pasted text (at most 25 words), so an invented fact shows as a `[V]` with
  no quotation — grep the quote in the source before acting on it.
- Round two works unchanged: `--mode research --round2 round1.md`.
- Exit codes, the findings sidecar and `--deep` behave as in default mode; only the prose changes.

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
`--require-marking` turns that into exit 5, and the findings sidecar is written flagged `[unmarked]`. Short answers to short
briefs are often legitimately unmarked, which is why it warns by default rather than failing.

| exit | meaning |
|---|---|
| 0 | a critique was produced |
| 2 | the brief, the credentials, or an `--out` already taken — the critic never ran |
| 3 | the model spent its budget reasoning and returned nothing. Re-run it; the same input succeeds |
| 4 | the API failed, timed out, or the stream was truncated |
| 5 | `--require-marking` was given and some numbered finding carries no `[V]`/`[I]` of its own |

A run that fails on the API (exit 3, or 4 before promotion) never writes `--out`; its partial
transcript is left at `<out>.incomplete`. Exit 5 leaves `--out` and a flagged sidecar; an exit 4
from the sidecar write leaves `--out` with no sidecar.

Set `CRITIQUE_LIVE_LOG=/path/to/log` to watch a run with `tail -f`. It is off by default because
everything `--source` pastes would be written there.

Do not delegate a critique to a subagent whose only report is its reply. Transcripts have survived
on disk while the critiques inside them were lost that way. Always `--out` to a file, then read the
file.

## Worker mode

`--worker --system <prompt.md>` runs DeepSeek as a cheap reader, not a critic: your prompt is sent as-is, the `[V]`/`[I]` marking check is skipped and no findings sidecar is written (the reply is data). Use it for bulk reading, condensing and heavy work where DeepSeek is cheaper.

    python3 critique.py brief.md --out reply.md --worker --system prompt.md --source big-file.txt

Everything `--source` pastes is sent to DeepSeek. Decide what you are willing to send before pasting project code or transcripts.

Helpers: `condense.py TRANSCRIPT OUT [lean]` flattens a session transcript to plain text for a reader with no tools; `qcheck.py REPORT [RECORD...]` checks every quote in a worker's report against the frozen files or record (a report whose quotes fail is not evidence). Prompts `ds-reader-prompt.md` and `ds-cold-prompt.md` are worked examples from one design-system experiment, reading agent-run transcripts; adapt them before reuse. Each script has `--selftest` (no API call).

## Files in this skill

| file | why it exists |
|---|---|
| `SKILL.md` | this file — when to use the critic and how to read what comes back |
| `critique.py` | the tool. Python 3 standard library only, no packages to install |
| `critique-prompt.md` | the system prompt sent on every call. The actual product; edit this to change behaviour |
| `condense.py`, `qcheck.py` | worker-mode helpers; `--selftest` on each |
| `ds-reader-prompt.md`, `ds-cold-prompt.md` | worker prompts for reading run transcripts |
| `critique-prompt-research.md` | the system prompt for `--mode research`; same marking rules, research-specific attack list |

A run also produces `<out>.findings` — the findings verbatim plus the `brief-sha256:`/`source-sha256:` binding lines; `--round2` reads it.
