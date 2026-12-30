# Adapters

Select one or more tools with `harness init --harness claude,cursor` or let `harness init --auto` look for the markers below.

| Adapter | Detection marker | Skills or instructions | Configuration or scripts |
| --- | --- | --- | --- |
| `aider` | `.aider.conf.yml` | `CONVENTIONS.md` | `.aider.conf.yml` |
| `claude` | `.claude` | `.claude/skills` | `.claude/settings.json` |
| `cline` | `.clinerules` | `.clinerules` | `.clinerules/00-harness-instincts.md` |
| `codex` | `.agents` | `.agents/skills` | `.codex/hooks.json` |
| `cursor` | `.cursor` | `.cursor/rules` | `.cursor/hooks.json` |
| `generic` | Explicit only | `.harness/skills` | `.harness/hooks` |
| `kiro-cli` | `.kiro` | `.kiro/skills` | `.kiro/hooks` |
| `kiro-desktop` | `.kiro` | `.kiro/steering` | `.kiro/hooks` |
| `opencode` | `opencode.json` | `.opencode/skills` | `.opencode/plugins/harness.js` |

## What gets installed

All projects get shared instructions, project memory and copies of the hook scripts. The CLI creates missing settings and leaves existing tool configurations for [manual merging](cli.md#claude-settings-merge).

- **Claude Code and Codex** receive `<name>/SKILL.md` directories and session, pre-tool and post-tool handlers. The generated Codex tool matchers target Bash. Its commands need a Git root.
- **Cursor** receives `.mdc` rules with `alwaysApply: false` and session, pre-tool and after-edit handlers.
- **Kiro CLI and Desktop** share a marker and hook directory. Select just one explicitly if needed. The CLI receives skill directories and Desktop receives Markdown steering files with `inclusion: auto`. Copies of `AGENTS.md` and `MEMORY.md` in `.kiro/` are separate files. `memory sync` writes to the project root.
- **OpenCode** receives skill directories and a JavaScript plugin for before and after tool execution. Its plugin does not invoke the session-start script. The root `opencode.json` is a detection marker.
- **Cline** receives flat Markdown rules, including instructions for running scripts manually.
- **Aider** receives combined skills in `CONVENTIONS.md`. Add that file to `read` in an existing configuration. No lint or test command is wired.
- **Generic** receives skill directories and scripts for manual use.

## Updating a project

Preview changes with `harness init --migrate --dry-run`. Migration fills gaps and can refresh the map. To update an unchanged managed script, preview `harness init --force --dry-run` and review the changes before applying `--force`. Compare settings manually if a tool already has a configuration. Run `harness doctor --strict` to check the result.

## Custom adapters

`harness adapter add mytool` creates a scaffold under `.harness/adapters/mytool/`. Set its `skillPath`, then preview `harness init --harness mytool --migrate --dry-run`. A custom path alone cannot define new tool event handlers. `harness adapter remove mytool` removes the scaffold. Review previously installed files separately.
