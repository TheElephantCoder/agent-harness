---
name: performance
description: Measure local CLI overhead and task costs separately.
version: 1.0.0
allowed-tools: [read, grep, glob, bash]
triggers:
  - "optimize"
  - "performance"
  - "slow"
  - "tokens"
metadata:
  category: performance
---

# Performance

Start with a targeted search and `.harness/MAP.md` if available. Read relevant files, batch independent operations and summarize long logs.

Run `harness bench --quick` in a clean project, then `harness bench --quick --compare` after the change. This runs real hooks and replaces the baseline. Record CLI startup, mean hook times and skill size estimates. The formatter can change unstaged files.

For task-level results, repeat the same prompts on the same model and fixture. Record passing attempts, actual tokens, tool calls and elapsed time from the driver. Report failures alongside savings. Use `harness cost` to estimate file sizes before loading context.
