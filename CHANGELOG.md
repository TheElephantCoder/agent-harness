# Changelog

## Unreleased

- Find relevant tracked files with `harness context`. Filter paths, cite source lines and export Markdown or JSON. Review staged snapshots independently from working copies.
- Compare file costs by directory or extension. Set an estimated token limit with `--budget` for CI.
- Preview memory pruning, inspect retention as JSON and back up the archive. Interactive pruning and optimization now ask before applying changes.
- Read project notes at session start. New installs use a neutral memory template. Python and Node generate matching Claude settings and Cline instructions.
- Scan staged Git contents even after further edits. Runtime packages exclude local findings, plans and operator notes.

Existing projects can preview script updates with `harness init --force --dry-run`. Merge existing settings manually using the [CLI guide](docs/cli.md#claude-settings-merge). Python 3.9+ and Git are required for task context.

## [0.4.0](https://github.com/TheElephantCoder/agent-harness/releases/tag/v0.4.0) · 2026-12-28

### Terminal workspace

- Run `harness` to browse project actions, tools and settings. Type part of a command to find it, then press Enter or click the matching row.
- Use `harness --plain` for a line-based menu or `harness --reduced-motion` to skip the startup animation.
- Check for updates with `harness upgrade --check`. When an update is available in the workspace, click the notice or press Ctrl+U. Set `NO_UPDATE_NOTIFIER=1` to turn off automatic checks.

### Project files

- Estimate the size of a file or directory with `harness cost`. Binary files and named pipes are skipped during directory scans.
- Both CLIs now keep memory and repository map checksums in sync with their own edits. If another command is updating the project manifest, retry after it finishes.
- Memory pruning counts Unicode characters across lines and leaves the archive alone when all notes fit. Both CLIs report invalid text before editing it.

### Installation and measurement

- Use the [installer or a source checkout](README.md#quick-start). Existing Homebrew and apt users can continue to use their package manager for updates.
- The [benchmark report](docs/benchmarks.md) includes pass counts and a script to reproduce the first comparison. These are historical experiments. No new model benchmarks were run for this version.

Previous releases are listed on [GitHub](https://github.com/TheElephantCoder/agent-harness/releases).
