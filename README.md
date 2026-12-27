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
- **Repository map** lists directories and key files in `.harness/MAP.md`. Refresh it when the layout changes.
- **Skills and hooks** package recurring instructions and checks for [supported tools](#works-with). Run `harness skill list` to inspect the available skills.
- **Research** keeps findings and plans under `research/` so the next session can check existing work before editing.
- **Project checks** verify installed files and scan staged changes for secrets with `harness doctor`.

## Performance

Token use depends on the task and model. In the first [Wordbox trial](docs/benchmarks.md#run-1-on-wordbox), harness used more tokens on average in four of six comparisons and fewer in two. The bare agent passed 17 of 18 attempts. With harness it passed 15 of 18. Those 36 attempts cover two models and three tasks on one small repository.

[See all trials](https://theelephantcoder.com/agent-harness/benchmark.html) · [Inspect the raw data](research/evidence/ab-results.jsonl) · [Compare on your project](docs/benchmarks.md#compare-on-your-own-project)

For local diagnostics, `harness bench --quick` times CLI startup and hooks, estimates skill sizes and checks adapters. Run `harness bench --compare` to compare with the last local baseline. Each run saves a new baseline in `.harness/bench.json`. For actual task usage, use the token counts in your agent logs.

## Works with

You write skills and memory once, harness installs to each tool.

- Claude Code -> `.claude/settings.json` + `.claude/skills/`
- OpenCode -> `.opencode/plugins/harness.js` + `.opencode/skills/`
- Codex -> `.codex/hooks.json` + `.agents/skills/`
- Cursor -> `.cursor/hooks.json` + `.cursor/rules/*.mdc`
- Kiro CLI -> `.kiro/hooks/` + `.kiro/skills/`
- Kiro (Desktop) -> `.kiro/hooks/` + `.kiro/steering/`
- Cline -> `.clinerules/*.md` + `AGENTS.md`
- Aider -> `.aider.conf.yml` + `CONVENTIONS.md`
- anything else -> `.harness/` + `AGENTS.md`

```
agent-harness/
  skills/       # shared
  instincts/    # shared
  memory/       # shared
  research/     # shared
  adapters/
    claude/
    opencode/
    codex/
    cursor/
    kiro-cli/
    kiro-desktop/
    cline/
    aider/
```

See [`adapters/`](adapters/) for the per-tool mappings.

## Quick start

On macOS or Linux, use Node.js 20 or newer with npm, Bash and Git. Choose one of two supported installation methods.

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

**In your own project**, run these commands from its root. Use `harness init --migrate` instead of `harness init --auto` to preserve existing configuration.

```bash
harness init --auto
harness doctor
harness
```

What `init` creates:

```
your-project/
  .harness/config.json
  .harness/hooks/
  AGENTS.md
  MEMORY.md
  .claude/skills/*/SKILL.md   # if you picked claude
  opencode.json               # if you picked opencode
  .cursor/rules/              # if you picked cursor
```

Day to day:

```bash
harness optimize             # prune MEMORY.md to budget, archive overflow
harness optimizations        # inspect project cost controls
harness doctor               # verify install, scan staged for secrets
harness bench --compare      # measure against baseline
harness skill list           # skills with ~token cost
harness skill search "hook"  # grep skills
harness memory sync "note"   # append + re-prune
harness security audit       # run the audit script here
```

## CLI

```
harness init [--harness <name>] [--auto] [--migrate] [--dry-run] [--force]
harness doctor [--fix] [--strict] [--json]
harness status
harness bench [--compare] [--quick]
harness optimize
harness optimizations [enable|disable] [name|all]
harness map
harness cost [path]
harness skill <list|search|info|add|remove|verify|lint|update> ...
harness memory <show|prune|sync|edit|stats|search|backup> [note]
harness instinct <list|enable|disable|test> [name]
harness research [query|search|remove] ...
harness security <audit|scan> [--staged]
harness adapter <list|add|remove> [name]
harness upgrade [--check]
```

Run `harness` to open the workspace. Click a section, then click anywhere on an action row to open it. In submenus, click a setting to toggle it or click **‹ Back** to return. The scroll wheel moves through long lists. Tab and Shift+Tab switch between Project, Tools, and Application. Use the arrow keys to highlight an action and Enter to open it. Type part of any command name to search across all three sections. Esc goes back.

The interactive menu checks for updates at most once every 24 hours per installation. Set `NO_UPDATE_NOTIFIER=1` to skip automatic checks, or run `harness upgrade --check` for an immediate check. When a newer version is available, click the **Update available** callout on the home screen or press **Ctrl+U**. Restart `harness` after a successful update. npm and Python installs use their existing updater. Official source checkouts update by fast-forwarding a clean `main` branch.

Use `harness --reduced-motion` to skip the animated wordmark. For screen readers, `harness --plain` prints the menus and Settings descriptions as ordinary terminal lines. Enter a command by name or by a unique part of its name.

`harness --help` has the rest. Also [`docs/cli.md`](docs/cli.md).

## How it fits together

```
adapter layer:  Claude Code | Codex | OpenCode | Cursor | Kiro CLI | Kiro | Cline | Aider
                -------------------------------------------------------------------------
harness core:   skills | instincts | memory | security | research
                cache + batch + compress (perf bits)
                ---------------------------------------------------------
your project:   .harness / MEMORY.md / AGENTS.md
```

No lock in. Adapters are just file mappings. Remove harness and your project still works, you just lose the caching and guardrails.

## Research first flow

For anything that touches more than a couple files:

1. research -> check `research/findings/`, grep codebase, web search if needed
2. plan -> write `research/plans/<task>.md` (approach, files, risks)
3. approve -> you give a quick ok (small low risk edits auto approve)
4. build -> implement
5. verify -> tests + `harness bench` + `harness doctor`
6. remember -> `harness optimize` prunes MEMORY.md to budget (overflow archived)

`instincts/research-first` blocks multi-file edits until the plan exists. Annoying at first, saves time later.

## Examples

```bash
# new next app with harness from the start
npx create-next-app@latest my-app && cd my-app
harness init --auto     # needs harness installed, see quick start
harness doctor --fix
```

Custom instinct after a TS edit:

```markdown
# instincts/my-check/SKILL.md

---

name: my-check
trigger: post-edit
when: "file =~ \\.ts$"

---

Run `npm run typecheck` after TS edits. Block commit on failure.
```

## Contributing

Small PRs are easiest to review. See [CONTRIBUTING.md](CONTRIBUTING.md).

Good first issues are labeled `skill`, `adapter`, `instinct`.

If you touch perf, include a before/after `harness bench`.

## Security

See [SECURITY.md](SECURITY.md). For vulns DM `@theelephantcoder` on Discord or open a GitHub issue and note it's private.

## License

[MIT](LICENSE) - TheElephantCoder

https://github.com/TheElephantCoder/agent-harness

## Contact

Business inquiries: contact@theelephantcoder.com
