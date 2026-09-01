# adversarial

A critic that attacks your work before you commit to it, run by a model from a different family
than the one that wrote it.

## What it does

`critique.py` sends a brief to `deepseek-v4-flash` and writes the reply to a transcript. The reply
is not an approval — the model is instructed to find the reasons the work is wrong. Round two
sends the revision back and rules on whether the findings were closed or papered over.

Sample, from a run against this repo's own streaming code:

> **1. Exit 0 does not require the stream to have completed. [V]**
> If the loop ends without ever seeing `[DONE]`, the generator just ends normally, and `main()`
> exits 0 whenever `content.strip()` is non-empty. A truncated response reads as a finished
> critique.

The `[V]` marks that claim as verified against pasted source rather than inferred; `[I]` marks an
inference. The prompt requires one or the other on every claim. That run found three real bugs;
all three were fixed.

## Why a different model

A model reviewing its own output shares its own blind spots — the same training, the same habits,
the same things it finds obviously fine. A flaw the generator cannot see is not a flaw it will
catch. So the work is written by Claude and attacked by DeepSeek, and the disagreement is the
product.

Anthropic describes the underlying pattern in
[Building Effective Agents](https://www.anthropic.com/engineering/building-effective-agents):

> In the evaluator-optimizer workflow, one LLM call generates a response while another provides
> evaluation and feedback in a loop.

The different-family requirement is not Anthropic's — it is this project's addition, and it is the
reason the tool exists rather than a prompt asking Claude to check its own work.

## When to reach for it, and when not

Before anything expensive to reverse: a schema about to be created, a plan about to be executed, an
architecture about to be committed to, a finding about to be acted on.

Not for a typo, a rename, or anything a test already proves.

## Setup

You need a DeepSeek account with credit on it — it is prepaid — and an accepted invite to this
repo. Everything after that, the installer does.

### 1. Get the files

```bash
git clone git@github.com:geldundliebe/adversarial.git
```

The repo is private, so this needs the invite accepted and a way to authenticate. SSH, above, needs
your key on GitHub. Over HTTPS, plain `git clone` fails with `could not read Username`, so use
[`gh`](https://cli.github.com) instead, which handles the login:

```bash
gh repo clone geldundliebe/adversarial
```

No `git` at all? Use **Code → Download ZIP** in the browser and unpack it.

### 2. Get a key

From [platform.deepseek.com](https://platform.deepseek.com) → **API keys**. Add credit at the same
time; a valid key on an empty account fails with HTTP 402. Copy the key — the installer asks for it.

### 3. Run the installer

```bash
cd adversarial
./install.sh
```

It checks your Python, copies the skill into `~/.claude/skills/`, asks for your key with the
terminal echo off, and makes one call to DeepSeek that proves in one go that the key is valid, the
account has credit, and the machine can reach the API.

Then it explains what your shell profile is and why the key has to live there, shows you the exact
line and the exact file, and asks before writing anything. Say no and it tells you what to add by
hand. It finishes with a real critique run against the installed copy, so a pass means it works
after you delete the clone.

Safe to re-run: it replaces a previous install rather than layering on it, and if your profile
already exports the key it offers to replace that line rather than adding a second one — two
exports means the last one silently wins, which is the failure you hit when rotating a key.

**Restart Claude Code afterwards.** The skill is only picked up on startup.

<details>
<summary>Installing by hand instead</summary>

```bash
mkdir -p ~/.claude/skills
cp -r adversarial/skills/adversarial ~/.claude/skills/
echo 'export DEEPSEEK_API_KEY="sk-your-key-here"' >> ~/.zshrc   # ~/.bashrc on bash
```

Open a new terminal and confirm with `echo $DEEPSEEK_API_KEY`. It has to print in the shell Claude
Code starts from, which is why it belongs in the profile rather than in one window.

To scope the skill to a single project instead, copy the folder into that repo's `.claude/skills/`.

Without Claude Code, skip the copy entirely and run `critique.py` from the clone.

</details>

### 4. Confirm it works

The installer already did this. To repeat it later, run the **installed** copy:

```bash
printf '# Brief\n\nAnswer in under 20 words: what is an adversarial critique for?\n' > /tmp/smoke.md
python3 ~/.claude/skills/adversarial/critique.py /tmp/smoke.md --out /tmp/smoke.log
```

Expect `[reasoning]`, then `[findings]`, then a token count.

| instead | means |
|---|---|
| `no DEEPSEEK_API_KEY in the environment` | the key is not in this shell |
| `HTTP 401 ... Your api key: ****0000 is invalid` | wrong or revoked key; the last four digits show which one was used |
| `the model returned no answer` | a DeepSeek hiccup, not a setup problem. Run it again |

## Using it

In Claude Code, **`/adversarial`** runs it directly. So does the word **"adversarial"** on its own
— "adversarial this", "run adversarial", "go adversarial on this plan" — along with "pressure test
this", "poke holes in this", and "red team it". The slash command always fires; the phrases are a
judgement Claude makes from the skill's description, reliable but not a guarantee.

Claude will also reach for it unprompted before a decision that looks expensive to reverse.

Outside Claude Code, or to drive it yourself:

```bash
CRITIQUE=~/.claude/skills/adversarial/critique.py

python3 "$CRITIQUE" BRIEF.md --out round1.md --source thing_being_reviewed.py
python3 "$CRITIQUE" REVISED.md --out round2.md --round2 round1.md
```

Two rounds, then stop. A third means the premise is wrong, not the wording.

A brief that pastes real source with `--source`, states what was already decided, and asks numbered
specific questions produces findings. One that describes code in prose produces generalities.
`SKILL.md` covers this in full.

## What it touches

**Your code goes to DeepSeek.** Everything passed with `--source` is pasted into the request and
leaves your machine for a third-party API. That is the one thing to weigh before pointing it at
work code.

Otherwise it stays out of the way: one folder in `~/.claude/skills/` — no `settings.json`, no
hooks, no MCP server, no edit to your `CLAUDE.md`. It never runs unless asked, and writes only
where `--out` points, plus two sidecars beside it.

The one exception is the installer, and only if you let it: `install.sh` appends a single
`export DEEPSEEK_API_KEY=...` line to your `~/.zshrc` or `~/.bashrc`. It shows you the exact line
and the exact file and asks first, backs the file up before replacing an existing key, and takes
no for an answer — say no and it prints the line for you to add by hand. Nothing else in that file
is touched. Installing by hand skips this entirely.

## What it costs

A run takes **one to two minutes** — 55s on a short brief, 83s end-to-end with a 400-line file
pasted, at around a cent.

Input scales with what you paste: the brief plus every `--source` file, and nothing else. A 500-line
file comes to roughly 6,700 prompt tokens, of which the system prompt is a constant ~500 and mostly
served from DeepSeek's cache. Output runs 6,000–10,000 tokens and does not scale the same way.

`--deep` reasons harder: **about five and a half minutes** and five times the cost. It is worth
reaching for on a decision you cannot walk back, and not otherwise. Measured on the same brief
and the same pasted source:

| | wall clock | reasoning tokens | findings returned |
|---|---|---|---|
| default | 55s | 5,595 | 5,117 chars |
| `--deep` | 323s | 35,223 | 3,017 chars |

`--deep` spent 98% of its output budget thinking and returned the *shorter* critique. Both runs
found the same top-severity bug. Depth buys terser prose more reliably than it buys extra
findings, which is why it is a flag and not the default.

## What it can't do

**It cannot tell a real bug from an invented one.** This critic has invented an import that did not
exist while being right about the real hazard in the same paragraph. Verify every factual claim
against source before acting on it. Judgement is worth reading; facts are worth checking.

**The marking gate checks form, not truth.** The prompt requires every claim to carry a literal
`[V]` or `[I]`. The script splits the reply at each **numbered** finding — `### 1.`, `**2.`,
`### Finding 3` — and requires each to carry its own marking, ignoring anything inside a code
fence or backticks so that quoting the scheme cannot satisfy it. Short of that it warns and stamps
`[unmarked]` into the transcript; `--require-marking` makes it exit 5 and withholds the findings
sidecar, so an unmarked critique cannot reach round two unexamined.

Only numbered findings are checked, because everything else in a critique — an intro sentence, a
`## Concessions` block, a `## Priority order` summary — makes claims that are not findings and has
nothing to mark. An earlier version demanded a marking from every heading and rejected four of six
real critiques.

It is a floor, not a proof. Numbering is a proxy for "this is a finding" — no code can count claims
— so a reply that runs its findings together as unnumbered prose is not checked at all. It catches
the accident it was built for, a critique that marks its first finding and then forgets, and it
does not survive an adversary who is trying. It verifies the protocol, never the facts.

## How it works

One POST to DeepSeek's chat completions endpoint, streamed back as server-sent events and written
to a transcript as it arrives. Python 3 standard library only; nothing to `pip install`.

A successful run also writes `round1.md.findings` — the findings verbatim. `--round2` reads that
sidecar rather than parsing the transcript, so the model's reasoning is never fed back as though
it were findings.

An exit code is never a verdict: `2` is your setup — the brief, the key, a bad path; `3` is the
model returning nothing; `4` is the API, a truncated stream, or a failed write; `5` is
`--require-marking` refusing a reply in which a numbered finding carries no `[V]`/`[I]`. A
stream is truncated if it ends without `[DONE]` **or** if the model reports a `finish_reason` other
than `stop`, which is how a reply cut off at the token limit is caught. Only `0` and `5` write to `--out` at
all. A failed run leaves its partial transcript at `<out>.incomplete`, so a broken stream can never
be mistaken for a finished critique.

## The prompt

Sent as the system prompt on every call. This is the product; the Python moves bytes.

<!-- prompt:begin -- generated by tools/sync-readme.py, do not edit by hand -->

```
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

Rules of engagement, and the first one is the one that makes you useful:

- Distinguish what you VERIFIED in the pasted source from what you are INFERRING, per claim.
  An unmarked inference presented as fact is the failure mode that makes you worse than nothing,
  because it costs a reader more to check you than to think for themselves.
- Mark every claim with the literal [V] or [I], and use no other form. Not "Verified:", not bold,
  not prose saying you verified it — the two literals, because a reader and a script both have to
  find them, and prose that merely contains the word "verified" is indistinguishable from a claim
  that was actually checked. There is no third category: [X] is not a marking. A claim you cannot
  check is an [I], or it is a claim you should not be making.
- If a claim depends on code that was NOT pasted, say so and do not rule on it. "I cannot rule
  on this without seeing the caller" is a good answer.
- Concede points that survive. A review that finds fault with everything is noise, and it
  teaches the reader to discount you.
- No summary of the document back to the reader. They wrote it. Findings only, most serious
  first, each one naming what would have to change.
```

<!-- prompt:end -->

## Files

| file | why it exists |
|---|---|
| `install.sh` | sets up everything after the clone: Python check, the skill into `~/.claude/skills/`, the key taken and verified, the shell profile written with consent, and a real critique run to prove it works. POSIX sh, safe to re-run |
| `skills/adversarial/critique-prompt.md` | the system prompt. The whole product. Edit this to change what the critic does |
| `skills/adversarial/critique.py` | sends the brief, streams the reply to a transcript, and fails loudly rather than letting a truncated stream look like a finished critique. Python 3 standard library only |
| `skills/adversarial/SKILL.md` | what Claude Code reads to know when to reach for the critic unprompted, and how to read what comes back |
| `tools/sync-readme.py` | regenerates the prompt block above from `critique-prompt.md`, so the copy in this README cannot drift from the file. `--check` exits 1 if it has |
| `tests/test_critique.py` | every case is a bug that actually shipped. Standard library only, no test framework: `python3 tests/test_critique.py` |
| `README.md` | this file |
