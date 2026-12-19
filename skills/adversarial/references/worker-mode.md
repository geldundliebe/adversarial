# adversarial: Worker mode

`--worker --system <prompt.md>` runs DeepSeek as a cheap reader, not a critic: your prompt is sent as-is, the `[V]`/`[I]` marking check is skipped and no claims sidecar is written (the reply is data). Use it for bulk reading, condensing and heavy work where DeepSeek is cheaper.

    python3 critique.py brief.md --out reply.md --worker --system prompt.md --source big-file.txt

Everything `--source` pastes is sent to DeepSeek. Decide what you are willing to send before pasting project code or transcripts.

Helpers: `condense.py TRANSCRIPT OUT [lean]` flattens a session transcript to plain text for a reader with no tools; `qcheck.py REPORT [RECORD...]` checks every quote in a worker's report against the frozen files or record (a report whose quotes fail is not evidence). Prompts `ds-reader-prompt.md` and `ds-cold-prompt.md` are worked examples from one design-system experiment, reading agent-run transcripts; adapt them before reuse. Each script has `--selftest` (no API call).
