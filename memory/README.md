# Project memory

`harness init` creates `MEMORY.md` in the project root from [the project template](../templates/MEMORY.project.md) when missing. The file in this source directory is a note about developing agent-harness. Each tool can choose how to use the project files.

## Saving and finding notes

```bash
harness memory show
harness memory sync "The redirect regression is covered by tests/test_routes.py"
harness memory search redirect
harness memory stats
harness memory backup
```

Sync appends a dated note to the root file. Write the note yourself and leave out secrets. There is no automatic session summary or redaction. Backup copies the active file. Run `harness memory backup --archive` to copy the archive separately. Backups have dated names and a numeric suffix for repeat runs. Keep both backup patterns out of version control.

The session-start script prints the first 200 lines of root `MEMORY.md`, falling back to `memory/MEMORY.md` when absent. It then reads up to 100 lines from `memory/tiers/hot.md` if present. Other tiers and decision records are manual conventions. See [adapter behavior](../docs/adapters.md) for tools that need manual setup.

## Retention

Run `harness memory prune --dry-run` first. It shows estimated active tokens before and after pruning, lines moving to the archive and older lines that rotation would discard. It leaves notes, the archive and the project manifest untouched.

With `prune-memory` enabled, sync, prune and optimize try to keep the beginning of the file within approximately 2,000 tokens. The first ten lines are protected even when larger. Later lines go to `MEMORY.archive.md`. A new note can go straight to the archive, so search both files with `harness memory search`.

With `archive-rotate` enabled, `harness memory prune` and `harness optimize` keep only the last 500 archive lines. This can discard older entries even with pruning disabled. Sync alone does not rotate. To retain the full archive, run `harness optimizations disable archive-rotate` before pruning or optimizing.


## Inspect usage from scripts

`harness memory stats --json` reports active and archive token estimates, physical lines, heading counts and whether pruning and rotation are enabled. A missing archive is `null`. Empty files have zero lines. A final newline does not add an extra line. The report omits note text.


## Interactive safeguards

In **Tools → Memory**, use **Preview pruning** or **Backup archive** to prepare. The terminal menu shows a preview before applying pruning or running Optimize. Only `y` or `yes` confirms. Direct CLI commands remain non-interactive for scripts.
