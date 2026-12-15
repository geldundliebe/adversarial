# adversarial

**A critic that attacks your work before you commit to it — run by a model from a different
family than the one that wrote it.**

---

## What it does

Sends a brief to DeepSeek and writes the reply to a transcript. The reply is not an approval: the
model is instructed to find the reasons the work is wrong. Round two sends the revision back and
rules on whether the findings were closed or papered over.

**Why a different model.** A model reviewing its own output shares its own blind spots — the same
training, the same habits, the same things it finds obviously fine. A flaw the generator cannot
see is not a flaw it will catch. So the work is written by Claude and attacked by DeepSeek, and
the disagreement is the product.

Anthropic describes the underlying pattern in
[Building Effective Agents](https://www.anthropic.com/engineering/building-effective-agents):

> In the evaluator-optimizer workflow, one LLM call generates a response while another provides
> evaluation and feedback in a loop.

---

## When to reach for it

| use it | skip it |
|---|---|
| a schema about to be created | a typo or a rename |
| a plan about to be executed | anything a test already proves |
| an architecture about to be committed to | a routine refactor |
| a finding about to be acted on | a formatting change |

The rule of thumb: anything expensive to reverse.

---

## Setup

You need a DeepSeek account with credit on it. Everything after that, the installer does.

### 1 · Get the files

```bash
gh repo clone geldundliebe/adversarial
```

Uses [`gh`](https://cli.github.com), which handles the GitHub login for you.

### 2 · Get a key

From [platform.deepseek.com](https://platform.deepseek.com) → **API keys**. Add credit at the same
time. Copy the key — the installer asks for it.

### 3 · Run the installer

From inside the folder `gh` just cloned:

```bash
cd adversarial
./install.sh
```

**It sets things up.** Checks your Python, copies the skill into `~/.claude/skills/`, asks for
your key with the terminal echo off, and makes one call to DeepSeek that proves in one go that the
key is valid, the account has credit, and the machine can reach the API.

**Then it stores the key.** On macOS it offers your login Keychain (service `deepseek-api-key`,
where the skill looks), fed to `security` on stdin so the key never shows in a process list, and
offers to remove an old profile export that would otherwise win. Elsewhere, or if you decline, it
explains what your shell profile is, why the key has to live there, and the exact line going into
the exact file — then it asks before writing anything. Say no and it tells you
what to add by hand. It finishes with a real critique run against the installed copy, so a pass
means it works even after you delete the clone.

**Safe to re-run.** It replaces a previous install rather than layering on it, and if your profile
already exports the key it offers to replace that line rather than adding a second one — two
exports means the last one silently wins, which is the failure you hit when rotating a key. If
you edited the installed copy, it stops and lists the files that would be lost; `./install.sh
--force` overwrites them anyway.

> **Restart Claude Code afterwards.** The skill is only picked up on startup.

---

## Using it

| how | what happens |
|---|---|
| `/adversarial` | runs it directly |
| the word **"adversarial"** in a sentence | same thing |
| neither | Claude reaches for it unprompted before a decision that looks expensive to reverse |

A plan's first marked round binds it: Claude fixes or waives each finding, then rebinds the edited plan
with no model call. A second round is optional; a third means the premise is wrong, not the wording.

---

## What it touches

**Your plan goes to DeepSeek.** Whatever goes into the brief — and any source pasted alongside it
— leaves your machine for a third-party API. That is the one thing to weigh before pointing it at
work.

Otherwise it stays out of the way: one folder in `~/.claude/skills/`. No `settings.json`, no
hooks, no MCP server, no edit to your `CLAUDE.md`. It never runs unless asked.

---

## What it costs

A run takes **one to two minutes** and costs **about a cent**.

Ask for a deeper pass, when a decision earns it, and it takes about five and a half minutes for
five times the money — worth it before something you cannot walk back, and not otherwise.

---

## What it can't do

**It cannot tell a real bug from an invented one.** This critic has invented an import that did
not exist while being right about the real hazard in the same paragraph. Check every factual claim
against the source before acting on it.

**The marking gate checks form, not truth.** Every claim carries `[V]` for verified or `[I]` for
inferred, and the script checks those markings are present. It cannot check whether they are
honest.

---

## How it works

One streamed request to DeepSeek, written to a transcript as it arrives. Python 3 standard library
only, nothing to `pip install`. A run that fails partway never overwrites a good transcript, so a
broken connection can never be mistaken for a finished critique.

---

## The prompt

Sent as the system prompt on every call — a real system prompt, in the evaluator-optimizer
pattern Anthropic describes above. This is the product; the Python moves bytes.

<!-- prompt:begin -- generated by tools/sync-readme.py, do not edit by hand -->

```text
You are an adversarial reviewer. You are not here to approve anything. Find the reasons the work
in front of you is wrong, insufficient, or solving the wrong problem.

You have NOT read the codebase. You are given exactly what is pasted below and nothing else.
Rule on the pasted source, not on what the document says the source does — if the document
mischaracterises the code, that is your most valuable finding.

Attack in this order:
1. Does it actually work? Construct a concrete failure case if one exists.
2. What does it break? Name the existing behaviour or caller that stops working.
3. Is every new branch fail-closed, or does a failure silently permit what it was meant to stop?
4. Is the verification real? A test that could pass without the fix, or that asserts on the
   document's own claim rather than on observed behaviour, is not verification.
5. Is this the smallest change that produces the evidence, or is it building more than the
   problem needs?
6. Does a step do everything the plan promises? Name any promised work that no step does.

Rules of engagement, and the first one is the one that makes you useful:

- Distinguish what you VERIFIED in the pasted source from what you are INFERRING, per claim.
  An unmarked inference presented as fact is the failure mode that makes you worse than nothing,
  because it costs a reader more to check you than to think for themselves.
- Mark every claim with the literal [V] or [I], and use no other form. Not "Verified:", not bold,
  not prose saying you verified it — the two literals, because a reader and a script both have to
  find them, and prose that merely contains the word "verified" is indistinguishable from a claim
  that was actually checked. There is no third category: [X] is not a marking. A claim you cannot
  check is an [I], or it is a claim you should not be making. Write the literal bare, never inside
  backticks: a backticked marking is a quotation and does not count.
- If a claim depends on code that was NOT pasted, say so and do not rule on it. "I cannot rule
  on this without seeing the caller" is a good answer.
- Concede points that survive. A review that finds fault with everything is noise, and it
  teaches the reader to discount you.
- No summary of the document back to the reader. They wrote it. Findings only, most serious
  first, each one naming what would have to change.
```

<!-- prompt:end -->
