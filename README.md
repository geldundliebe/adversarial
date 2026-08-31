# adversarial

A critic that attacks your work before you commit to it, run by a model from a different family
than the one that wrote it.

## What it does

`critique.py` sends a brief to `deepseek-reasoner` and writes the reply to a transcript. The reply
is not an approval — the model is instructed to find the reasons the work is wrong. Round two
sends the revision back and rules on whether the findings were closed or papered over.

Sample, from a run against this repo's own streaming code:

> **1. Exit 0 does not require the stream to have completed. (V)**
> If the loop ends without ever seeing `[DONE]`, the generator just ends normally, and `main()`
> exits 0 whenever `content.strip()` is non-empty. A truncated response reads as a finished
> critique.

The `(V)` marks that claim as verified against pasted source rather than inferred. The prompt
requires that marking on every claim. That run found three real bugs; all three were fixed.

## Why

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

## When

Before anything expensive to reverse: a schema about to be created, a plan about to be executed, an
architecture about to be committed to, a finding about to be acted on.

Not for a typo, a rename, or anything a test already proves.

## How

### 1. Get a key

From [platform.deepseek.com](https://platform.deepseek.com) → **API keys**. DeepSeek is **prepaid**,
so add credit at the same time. Besides the key you need Python 3 and `git`; nothing else, and
nothing to `pip install`.

```bash
# macOS (zsh) → ~/.zshrc          Linux / WSL → ~/.bashrc
echo 'export DEEPSEEK_API_KEY="sk-your-key-here"' >> ~/.zshrc
```

Open a new terminal, then confirm with `echo $DEEPSEEK_API_KEY`. It must print in the shell Claude
Code starts from, which is why it belongs in the profile and not in one terminal window.

<details>
<summary>macOS alternative: the Keychain</summary>

The key lives encrypted instead of in a readable dotfile. The env var is checked first, this
second. macOS only.

```bash
security add-generic-password -s deepseek-api-key -a $USER -w
```
</details>

### 2. Install

```bash
git clone git@github.com:geldundliebe/adversarial.git
mkdir -p ~/.claude/skills
cp -r adversarial/skills/adversarial-critique ~/.claude/skills/
```

This repo is private, so cloning needs an accepted invite and a way to authenticate. SSH, above,
needs your key on GitHub. Over HTTPS, plain `git clone` fails with `could not read Username`;
use [`gh`](https://cli.github.com) instead, which handles the login:

```bash
gh repo clone geldundliebe/adversarial
```

Restart Claude Code. That is the whole install — script, prompt and skill are one folder and travel
together. To scope it to a single project instead, copy it to that repo's `.claude/skills/`.

Without `git`, use GitHub's **Code → Download ZIP** and copy the same folder out of the archive.

Without Claude Code, skip the copy and run the script from the clone. It needs Python 3 and nothing
else.

### 3. Confirm it works

Run it against the **installed** copy, so this still works after the clone is deleted:

```bash
printf '# Brief\n\nAnswer in under 20 words: what is an adversarial critique for?\n' > /tmp/smoke.md
python3 ~/.claude/skills/adversarial-critique/critique.py /tmp/smoke.md --out /tmp/smoke.log
```

Expect `[reasoning]`, then `[findings]`, then a token count.

| instead | means |
|---|---|
| `no DEEPSEEK_API_KEY in the environment` | the key is not in this shell |
| `HTTP 401 ... Your api key: ****0000 is invalid` | wrong or revoked key; the last four digits show which one was used |
| `the model returned no answer` | a DeepSeek hiccup, not a setup problem. Run it again |

### 4. Run it

In Claude Code, say "pressure test this", "poke holes in this", or "red team it". Directly:

```bash
CRITIQUE=~/.claude/skills/adversarial-critique/critique.py

python3 "$CRITIQUE" BRIEF.md --out round1.md --source thing_being_reviewed.py
python3 "$CRITIQUE" REVISED.md --out round2.md --round2 round1.md
```

A successful run also writes `round1.md.findings` — the findings verbatim. `--round2` reads that
sidecar rather than parsing the transcript, so the model's reasoning is never fed back as though
it were findings.

Two rounds, then stop. A third means the premise is wrong, not the wording.

A brief that pastes real source with `--source`, states what was already decided, and asks numbered
specific questions produces findings. One that describes code in prose produces generalities.
`SKILL.md` covers this in full.

An exit code is never a verdict: `2` is your setup — the brief, the key, a bad path; `3` is the
model returning nothing; `4` is the API or a truncated stream; `5` is `--require-marking` refusing
a reply that marked no claim verified or inferred. Only `0` and `5` write to `--out` at all.
A failed run leaves its partial transcript at `<out>.incomplete`, so a broken stream can never be
mistaken for a finished critique.

That is the failure the code catches. The one it does not is a confident, exit-0 finding that is
simply wrong — the script cannot tell a real bug from an invented one, and this critic has invented
an import that did not exist while being right about the real hazard in the same paragraph. Verify
every factual claim against source before acting on it. The prompt requires each claim to be marked
verified or inferred; treat an unmarked claim as inferred.

The code checks that much. A reply that marks nothing warns and stamps `[unmarked]` into its own
transcript; `--require-marking` makes that exit 5 and withholds the findings sidecar, so it cannot
be fed to a second round unexamined. That verifies the protocol, never the facts.

Roughly 3,500 tokens in and 36,000 out for a 200-line file, and **about five minutes**. The
reasoning phase is most of both. It is not hung.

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

- Distinguish what you VERIFIED in the pasted source from what you are INFERRING. Say which,
  explicitly, per claim. An unmarked inference presented as fact is the failure mode that makes
  you worse than nothing, because it costs a reader more to check you than to think for
  themselves.
- If a claim depends on code that was NOT pasted, say so and do not rule on it. "I cannot rule
  on this without seeing X" is a good answer.
- Concede points that survive. A review that finds fault with everything is noise, and it
  teaches the reader to discount you.
- No summary of the document back to the reader. They wrote it. Findings only, most serious
  first, each one naming what would have to change.
```

<!-- prompt:end -->

## Files

| file | why it exists |
|---|---|
| `skills/adversarial-critique/critique-prompt.md` | the system prompt. The whole product. Edit this to change what the critic does |
| `skills/adversarial-critique/critique.py` | sends the brief, streams the reply to a transcript, and fails loudly rather than letting a truncated stream look like a finished critique. Python 3 standard library only |
| `skills/adversarial-critique/SKILL.md` | what Claude Code reads to know when to reach for the critic unprompted, and how to read what comes back |
| `tools/sync-readme.py` | regenerates the prompt block above from `critique-prompt.md`, so the copy in this README cannot drift from the file. `--check` exits 1 if it has |
| `tests/test_critique.py` | every case is a bug that actually shipped. Standard library only, no network, no test framework: `python3 tests/test_critique.py` |
| `README.md` | this file |
