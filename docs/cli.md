# CLI

Run commands from the project root. `harness --version` prints the installed version. `harness --help` lists commands and flags.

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

The context, budget and retention options below are in the development build after v0.4.0. See [the release history](../CHANGELOG.md) for version boundaries.

## Interactive menu

Run `harness` in a terminal. Tab or Shift+Tab switches sections, arrow keys move, Enter selects and Esc goes back. Click a row or type part of its name to find it. Use `harness --plain` for a line-based interface and `harness --reduced-motion` to skip the animation. Open **Tools → Task context** to search source or inspect changes. Use **Tools → Token costs** for a file, directory or extension breakdown. See [updating](#upgrade) for the update callout.

## gui

`harness gui` serves the current project on `127.0.0.1`. It starts at port 5000 or the value of `--port` and tries up to ten ports. Open the address it prints. Use the Node build for the web server.

Inspect files, skills, memory and activity. Ctrl+K or Cmd+K opens Find command. You can append a memory note, so treat this as a project editor. Use a terminal for shell access and installing updates. Stop the server with Ctrl+C.

## init

```bash
harness init --auto --dry-run
harness init --harness claude,codex
harness init --migrate
harness init --harness cursor --migrate
```

Choose a single adapter or a comma-separated list. Auto-detection uses [project markers](adapters.md). An empty project gets the shared files even without a match. Use `--harness generic` to include plain skill files.

- `--dry-run` previews what would be created (`+`), overwritten (`!`) or skipped (`=`).
- A first install seeds `AGENTS.md` and `MEMORY.md`, copies scripts to `.harness/hooks/` and records installed paths in `.harness/config.json`. The default settings also generate `.harness/MAP.md`.
- Repeating plain `init` fails on an initialized project. Use `--migrate` to add missing files and refresh the managed map.
- `--force` can replace unchanged managed files. It preserves existing memory, untracked user files and edited copies. Keep edits to the generated map elsewhere because map generation can replace it.
- Existing tool settings are left for [manual merging](#claude-settings-merge). Review the generated commands before trusting them. A successful install alone does not establish that your editor has loaded the hooks.

## doctor

Checks the install and the project. Exit code is 1 when anything fails, so it works as a CI gate.

- skills: every `SKILL.md` present with `name` and `description` frontmatter
- hooks: every hook script present and executable (`--fix` chmods them back)
- adapters: every `adapter.json` parses and has `name` plus `skillPath`, every referenced `transpile.sh` exists and is executable
- project: every file in `.harness/config.json` still present (only when initialized)
- memory: warns when `MEMORY.md` passes ~4k tokens
- security: scans staged git changes for secret patterns (keys, tokens)
- local models: reports resident ollama runners with RSS; warns when more
  than one model is resident (switching residue) and points at optimize

`--strict` turns warnings into failures. `--json` prints one machine-readable
object (`{ok, failures, warnings, version}`) instead of the human lines.

## status

Read-only project snapshot, one screen: init state, `MEMORY.md` size in
`~tokens`, research finding count, last benchmark age with its cold-start,
optimizations on/off, then the install (version, skill count with `~tokens`,
hook count with executable count, adapter validity, resident ollama runners
with RSS). Missing pieces print as
missing, never as failures. Also a menu entry.

## bench

Runs the installed hook scripts and replaces `.harness/bench.json`. The post-edit hook can format unstaged tracked files. Benchmark in a clean checkout. For task-level token usage, see the [A/B protocol](benchmarks.md#compare-on-your-own-project).

Local measurements include

- cold-start: time to spawn the CLI (`want <1500ms`)
- hooks: each hook script executed (3 runs, 1 with `--quick`), mean ms plus exit code
- skills: per-skill and total `~tokens` (`want <50k`)
- adapters: parse plus validate all `adapter.json`
- ollama: resident runners with RSS and model names, recorded into the
  baseline (record-only; model switches make runs incomparable, so no diff)

`bench --compare` diffs the fresh run against the saved baseline. First run just saves it.

## optimize

**Check for active Ollama work first.** This command can terminate local model runners and interrupt inference. It also handles memory pruning and archive rotation, checks executable permissions, measures hooks when enabled and reports skill sizes. Use `harness memory prune` for memory maintenance alone.

## optimizations

```bash
harness optimizations
harness optimizations disable archive-rotate
harness optimizations enable map-index
```

Settings default to enabled. They are saved in `.harness/config.json`. Use `all` to change them together.

| Setting | Effect |
| --- | --- |
| `slim-agents` | Selects the short instructions template when creating `AGENTS.md`. |
| `prune-memory` | Targets roughly 2,000 tokens at sync, prune and optimize. At least the first ten lines are kept when present, even if longer. |
| `map-index` | Writes the repository map during initialization and migration. |
| `fast-hooks` | Allows optimize to disable slow hooks averaging over two seconds. |
| `archive-rotate` | During prune or optimize, retains the last 500 archive lines and drops older lines. Sync alone does not rotate. |

See [memory retention](../memory/README.md) before pruning.

## map

`harness map` writes `.harness/MAP.md` from the current directory. It indexes up to 200 eligible source files and includes selected symbols. Hidden paths, vendor directories and symlinks are excluded. Regenerate after moving files. Keep hand-written notes outside the generated map.

## context

Use `harness context "redirect loop"` to find tracked source files. See [task context](context.md) or `harness context --help` for options.

## cost

```bash
harness cost
harness cost docs/
harness cost README.md
harness cost --all
```

`harness cost --json docs` returns every file with its relative path (`rel`) and estimated `tokens`, plus the total and skip counts. Missing paths produce an error object and a nonzero exit code.

Use `harness cost docs --budget 8000 --json` in CI. Totals above the limit exit 1. Equality passes. The report includes `budget` and `withinBudget`. A limit covers readable files, so also check skipped file counts.

Use `--group dir` for each containing directory or `--group ext` for case-insensitive extensions. Groups show total tokens and file count. JSON retains the underlying rows.

The default view shows up to 12 rows. `--all` removes that display limit. The estimates assume four characters per token. These are comparisons with context budgets, not model billing records.

Directory walks skip binary files detected by a NUL byte in the first 8 KiB and files over 512 KiB. An explicit binary or oversized file contributes zero tokens and appears in the skip counts. A missing path returns an error. Hidden paths, symlinks and vendor directories are excluded from traversal.

## skill / instinct / memory / adapter

```bash
harness skill list        # name, description, ~tokens from frontmatter
harness skill search tok  # grep names, descriptions, bodies
harness skill info NAME   # print the SKILL.md
harness skill add owner/repo[@ref]     # GitHub tarball, validate, pin
harness skill add https://host/skill.md  # raw file, same validation
harness skill add https://host/pack.tar.gz  # archive with SKILL.md inside
harness skill add --path ./dir           # local dir (SKILL.md at root or skills/*/)
harness skill remove NAME   # delete project-added skill + drop its pin
harness skill verify [NAME] # re-check pins against files
harness skill lint [NAME]   # frontmatter name/description check
harness skill update NAME   # re-fetch from the pinned source, skip if unchanged
harness instinct list     # hook scripts with exec bit
harness instinct disable guard   # chmod -x matching hooks (enable reverses)
harness instinct test guard      # run matching hooks now, print ms + exit
harness memory show       # print MEMORY.md
harness memory sync "note"  # append a dated note, prune if enabled
harness memory prune --dry-run # preview moves and archive losses
harness memory backup --archive # preserve the current archive
harness memory stats --json # machine-readable counts and retention settings
harness memory prune      # apply pruning and archive rotation settings
harness memory edit       # open MEMORY.md in $EDITOR (terminal only)
harness memory stats      # tokens, lines, sections (+ archive)
harness memory search tok # grep MEMORY.md + archive, file:line hits
harness memory backup     # timestamped copy next to MEMORY.md
harness adapter list      # supported harnesses from adapters/
harness adapter add mytool  # scaffold .harness/adapters/mytool/ (fill skillPath, init picks it up)
harness adapter remove mytool  # drop a custom scaffold
harness research "query"  # capture a findings stub to fill in
harness research          # list captured findings
harness research search tok  # grep findings (a leading search/remove word is a subcommand, not a query)
harness research remove NAME # delete a finding stub
harness security audit    # run security/audit.sh here (scan = --staged)
harness security scan     # inspect staged Git blobs
```

`init` records a sha256 per installed file in `.harness/config.json`
(plus `addedSkills` pins from `skill add`). `doctor` re-hashes and reports
missing or modified files. Old manifests without hashes still verify by existence.

`instinct` operates on the installed hook scripts. A project copy or a tool setting can still be active after you change an executable bit. Review [hook behavior](../instincts/README.md) and the [audit scope](../security/README.md).

## upgrade

Run `harness upgrade --check` to check the source associated with your installation. `harness upgrade` attempts an update. Restart the CLI afterwards. A source checkout must be clean and on the official `main` branch to fast-forward. An old package source may lag the [published releases](https://github.com/TheElephantCoder/agent-harness/releases).

The full-screen menu caches the update check for 24 hours. Press Ctrl+U or click **Update available** when offered. Set `NO_UPDATE_NOTIFIER=1` to skip the automatic check.

## claude settings merge

Compare these entries with your existing `.claude/settings.json`. Keep unrelated keys and add only missing handlers to the corresponding event arrays. Timeouts are in seconds. Older Python-generated settings may contain millisecond values and a `PreCommit` entry. Review those entries manually. Run `harness security scan` separately before committing.

### `.claude/settings.json`

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "./.harness/hooks/session-start--hydrate.sh",
            "timeout": 15
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Bash|Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "./.harness/hooks/pre-tool--guard.sh",
            "timeout": 5
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "./.harness/hooks/post-edit--check.sh",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

## cursor / codex / kiro merge snippets

Use the same merge process for these files. Codex commands resolve paths from the Git root. Review the hooks in your tool before enabling them.

### `.cursor/hooks.json`

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      {
        "command": ".harness/hooks/session-start--hydrate.sh",
        "timeout": 15
      }
    ],
    "preToolUse": [
      {
        "command": ".harness/hooks/pre-tool--guard.sh",
        "timeout": 5
      }
    ],
    "afterFileEdit": [
      {
        "command": ".harness/hooks/post-edit--check.sh",
        "timeout": 5
      }
    ]
  }
}
```

### `.codex/hooks.json`

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|resume",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$(git rev-parse --show-toplevel)\"/.harness/hooks/session-start--hydrate.sh",
            "timeout": 15
          }
        ]
      }
    ],
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$(git rev-parse --show-toplevel)\"/.harness/hooks/pre-tool--guard.sh",
            "timeout": 5
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "bash \"$(git rev-parse --show-toplevel)\"/.harness/hooks/post-edit--check.sh",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

### `.kiro/hooks/session-hydrate.json`

```json
{
  "version": "v1",
  "hooks": [
    {
      "name": "harness hydrate on session start",
      "trigger": "SessionStart",
      "action": {
        "type": "command",
        "command": "./.harness/hooks/session-start--hydrate.sh"
      },
      "timeout": 15
    },
    {
      "name": "harness hydrate on agent spawn",
      "trigger": "Agent Spawn",
      "action": {
        "type": "command",
        "command": "./.harness/hooks/session-start--hydrate.sh"
      },
      "timeout": 15
    }
  ]
}
```

### `.kiro/hooks/pre-tool-guard.json`

```json
{
  "version": "v1",
  "hooks": [
    {
      "name": "harness pre-tool guard",
      "trigger": "Pre Tool Use",
      "action": {
        "type": "command",
        "command": "./.harness/hooks/pre-tool--guard.sh"
      },
      "timeout": 5
    }
  ]
}
```

### `.kiro/hooks/post-tool-check.json`

```json
{
  "version": "v1",
  "hooks": [
    {
      "name": "harness post-edit check",
      "trigger": "Post Tool Use",
      "action": {
        "type": "command",
        "command": "./.harness/hooks/post-edit--check.sh"
      },
      "timeout": 5
    }
  ]
}
```
