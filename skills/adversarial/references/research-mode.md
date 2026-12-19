# adversarial: Research mode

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
- Exit codes, the claims sidecar and `--deep` behave as in default mode; only the prose changes.
