# Hook scripts

An instinct is a Bash script under `instincts/<name>/`. The CLI copies scripts to `.harness/hooks/<name>--<script>.sh`. The [adapter](../docs/adapters.md) determines which scripts run automatically. The CLI generates tool settings directly. The source `hook.json` descriptions use milliseconds, while the generated JSON examples in the [CLI guide](../docs/cli.md#claude-settings-merge) use seconds.

| Script | Behavior |
| --- | --- |
| `session-start/hydrate.sh` | Prints the beginning of project memory and optional hot notes. |
| `pre-tool/guard.sh` | Checks standard input for three markers and exits 2 on a match. Blocking depends on the host. |
| `post-edit/check.sh` | With npx and package.json, tries Prettier 3.3.3 on unstaged tracked changes. This can download Prettier and rewrite files. No type check runs. |
| `research-first/enforce.sh` | Optional check for more than two file path matches in a single input. Any visible entry in `research/plans/` satisfies it. Generated configurations leave this script unregistered. |

Run `harness instinct list` to inspect the installation. `harness instinct test guard` runs matching scripts with empty input. A successful test says nothing about whether your editor sends input to the script.

Enable and disable change executable permissions on installed scripts. Review the project copies and host settings separately. An explicit Bash invocation can run a readable script without its executable bit.
