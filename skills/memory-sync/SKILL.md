---
name: memory-sync
description: Save durable project notes and review memory retention.
version: 1.0.0
allowed-tools: [read, write, edit, bash, grep]
triggers:
  - "memory"
  - "remember"
  - "context"
metadata:
  category: memory
---

# Project memory

Read the project’s root `MEMORY.md`. Search archived decisions with `harness memory search "topic"`. If a session hook already printed the opening lines, load only the extra context you need.

Record verified findings with `harness memory sync "short note"`. Never include credentials or personal details. The CLI appends the text you supply. It may move the new note to the archive when the active file is full.

Use `harness memory stats` to check size. Before pruning, back up the active file and archive separately. Rotation can drop all but the last 500 archive lines. Preserve the full archive with `harness optimizations disable archive-rotate` when needed.
