# Research workflow

1. Search existing findings with `harness research search "routing"`. Confirm the source and version are still relevant.
2. Inspect code, run a small reproduction and check primary sources when needed.
3. Use `harness research "redirect loop"` to create a findings stub. Fill it in using the [template](template.md).
4. For multi-file changes, write a plan in `research/plans/`. Record the approach, risks, alternatives and tests. Agree on it with the reviewer before editing.
5. Record what worked, including any evidence that changed your conclusion.

The CLI stores Markdown. Review and approval happen outside the CLI. The optional [research-first check](../instincts/README.md) cannot verify a plan’s contents or approval. This repository ignores local finding and plan Markdown files. Share reproducible, sanitized evidence under `research/evidence/`.
