---
name: research-first
description: Verify assumptions and plan multi-file changes before editing.
version: 1.0.0
license: MIT
allowed-tools: [read, grep, glob, bash, webfetch, websearch, write, edit]
triggers:
  - "implement"
  - "build"
  - "create"
  - "fix"
  - "refactor"
metadata:
  category: workflow
---

# Research first

1. Use `harness research search "topic"` to find prior work. Check versions and dates.
2. Search the relevant source and reproduce the behavior. Check primary documentation when needed.
3. Create a findings stub with `harness research "topic"` and record evidence, alternatives and open questions.
4. For multi-file work, agree on `research/plans/<task>.md` with the reviewer. Include files, risks and verification. An entry in the plans directory alone does not establish approval.
5. Run focused checks and the project suite. Record what changed and any remaining uncertainty.
