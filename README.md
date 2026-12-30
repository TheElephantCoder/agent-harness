# agent-harness

Keep project notes, a repository map and reusable skills alongside your code. Switch between coding agents without starting a new set of project instructions for each one.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Node](https://img.shields.io/badge/node-%3E%3D20-black)](package.json)

[Quick start](#quick-start) · [Supported tools](#works-with) · [CLI](#cli) · [Benchmarks](#performance)

## What it does

If a bug takes three sessions to track down, the next session should know which test reproduces it. Record that in the project, where you can read it, edit it and share it with another tool.

```bash
harness memory sync "Run pytest tests/test_routes.py to reproduce the redirect loop."
harness memory show
harness map
```

- **Project memory** keeps notes in `MEMORY.md`. Pruning moves overflow into `MEMORY.archive.md` with a target of about 2,000 tokens.
- **[Task context](docs/context.md)** ranks tracked project files for a query. Try `harness context redirect loop`.
- **Repository map** lists directories and key files in `.harness/MAP.md`. Refresh it when the layout changes.
- **Skills and hooks** package recurring instructions and checks for [supported tools](#works-with). Run `harness skill list` to inspect the available skills.
- **Research** keeps findings and plans under `research/` so the next session can check existing work before editing.
- **Project checks** verify installed files and scan staged changes for secrets with `harness doctor`.

## Performance

Token use depends on the task and model. In the first [Wordbox trial](docs/benchmarks.md#run-1-on-wordbox), harness used more tokens on average in four of six comparisons and fewer in two. The bare agent passed 17 of 18 attempts. With harness it passed 15 of 18. Those 36 attempts cover two models and three tasks on one small repository.

[See all trials](https://theelephantcoder.com/agent-harness/benchmark.html) · [Inspect the raw data](research/evidence/ab-results.jsonl) · [Compare on your project](docs/benchmarks.md#compare-on-your-own-project)

For local diagnostics, `harness bench --quick` times CLI startup and hooks, estimates skill sizes and checks adapters. Run `harness bench --compare` to compare with the last local baseline. Each run saves a new baseline in `.harness/bench.json`. For actual task usage, use the token counts in your agent logs.

## Works with

Use `harness init --harness claude,codex` to target multiple tools. The built-in adapters cover Claude Code, Codex, OpenCode, Cursor, Kiro CLI, Kiro Desktop, Cline and Aider. Use `generic` for plain files and scripts.

[Compare all nine adapters](docs/adapters.md) for detection markers, output paths and hook support. Some adapters install instructions only. Changes to a generated copy stay local to that file.

## Quick start

On macOS or Linux, use Node.js 20 or newer with npm, Bash and Git. Use Python 3.9+ for task context and the full-screen terminal menu. Choose one of two supported installation methods.

**Install with the script** (default). The [installer](https://theelephantcoder.com/agent-harness/install.sh) downloads the current `main` build and uses npm to put `harness` on your path.

```bash
curl -fsSL https://theelephantcoder.com/agent-harness/install.sh | bash
```

To pin a published version, set `HARNESS_REF` to a [release tag](https://github.com/TheElephantCoder/agent-harness/releases) on the Bash side of the pipe. For a user-local install set `HARNESS_PREFIX="$HOME/.local"` and put `$HOME/.local/bin` on your path.

**Build from source** if you want to work on the CLI.

```bash
git clone https://github.com/TheElephantCoder/agent-harness.git
cd agent-harness
npm ci
npm run build
npm link
```

Direct npm, npx, pip, Homebrew and apt installs are retired. For an existing installation, run `harness upgrade --check` or consult the [Homebrew](docs/brew.md) and [apt](docs/apt.md) upgrade notes.

**In your own project**, run these commands from its root. For a previously initialized project, use `harness init --migrate` to fill gaps and refresh the managed map.

```bash
harness init --auto
harness doctor
harness
```

What `init` creates:

```
your-project/
  .harness/config.json
  .harness/MAP.md             # with map-index enabled
  .harness/hooks/
  AGENTS.md
  MEMORY.md
  .claude/skills/*/SKILL.md   # if you picked claude
  .opencode/plugins/harness.js # if you picked opencode
  .cursor/rules/              # if you picked cursor
```

Review new files before enabling hooks. The formatter can change unstaged files. Existing tool configuration needs a [manual merge](docs/cli.md#claude-settings-merge).

## Prepare a review

These commands are available in the development build after v0.4.0. From an initialized Git project, stage the changes you want reviewed, then run the following.

```bash
harness context --staged --markdown --lines 3 --budget 1200
harness cost README.md --budget 4000 --json
harness memory stats --json
harness memory prune --dry-run
harness security scan
```

The first command prints cited excerpts from staged files. Add a query to focus on one behavior. `cost` checks the working file and exits 1 above your chosen limit. The two memory commands report retention without editing notes. The final command scans the proposed commit for selected credential patterns.

Review excerpts before sharing. The [context guide](docs/context.md) covers filters, working copies and machine-readable results. See [memory maintenance](memory/README.md) for archive backups.

## CLI

```text
harness init [--harness <name>] [--auto] [--migrate] [--dry-run] [--force]
harness doctor [--fix] [--strict] [--json]
harness status
harness bench [--compare] [--quick]
harness optimize
harness optimizations [enable|disable] [name|all]
harness map
harness context [query] [options]
harness cost [path] [--all] [--json] [--budget N] [--group dir|ext]
harness skill <list|search|info|add|remove|verify|lint|update> ...
harness memory <show|prune|sync|edit|stats|search|backup> [note]
harness instinct <list|enable|disable|test> [name]
harness research [query|search|remove] ...
harness security <audit|scan> [--staged]
harness adapter <list|add|remove> [name]
harness upgrade [--check]
harness gui [--port <n>]
```

Run `harness --help` for usage or open the [command guide](docs/cli.md) for examples, effects and exit behavior.

Run `harness` to open the workspace. Click a section, then click anywhere on an action row to open it. In submenus, click a setting to toggle it or click **‹ Back** to return. The scroll wheel moves through long lists. Tab and Shift+Tab switch between Project, Tools, and Application. Use the arrow keys to highlight an action and Enter to open it. Type part of any command name to search across all three sections. Esc goes back.

The interactive menu checks for updates at most once every 24 hours per installation. Set `NO_UPDATE_NOTIFIER=1` to skip automatic checks, or run `harness upgrade --check` for an immediate check. When a newer version is available, click the **Update available** callout on the home screen or press **Ctrl+U**. Restart `harness` after a successful update. npm and Python installs use their existing updater. Official source checkouts update by fast-forwarding a clean `main` branch.

Use `harness --reduced-motion` to skip the animated wordmark. For screen readers, `harness --plain` prints the menus and Settings descriptions as ordinary terminal lines. Enter a command by name or by a unique part of its name.

Use `harness gui` to inspect a project in a browser. Press Ctrl+K or Cmd+K to find a command.

## Working with a project

1. Run `harness status` to see memory size, the last benchmark and installed tools.
2. Check `research/findings/` for earlier work. Use `harness research "redirect loop"` to start a finding, then fill in the evidence and plan any multi-file changes with your team.
3. Run your project tests. Use `harness doctor --strict` to check the installation and staged changes.
4. Save a short note with `harness memory sync "..."`. Review [memory retention](memory/README.md) before pruning. Archive rotation can drop older lines.

Use `harness optimizations` to inspect settings. [`harness optimize`](docs/cli.md#optimize) also runs hooks and can stop local Ollama runners, including active ones.

## Project resources

[Contributing](CONTRIBUTING.md) · [Change history](CHANGELOG.md) · [MIT license](LICENSE)

Report sensitive issues privately using [SECURITY.md](SECURITY.md). For business inquiries, contact contact@theelephantcoder.com.
