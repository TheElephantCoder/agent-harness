# Security checks

- `harness security audit` checks tracked working files. Outside Git it searches Markdown, TypeScript and Python files.
- `harness security scan` and `harness security audit --staged` read added, changed and type-changed Git index entries. Files edited after staging are checked as they would be committed. Deleted files and submodules are skipped. Run from the repository root.
- `harness doctor` separately inspects staged changes. Run your normal code review and secret scanner too.

The [audit script](audit.sh) looks for specific key and token patterns. It excludes documentation, skills, deployed .harness and .kiro directories, guard scripts and the scanner’s own examples. Matches report filenames without printing the matched secret. The local `security/allowlist.txt` can exempt a path. Review exceptions and expiry manually.

The [pre-tool guard](../instincts/pre-tool/guard.sh) checks supplied input for three markers. It cannot isolate a process, restrict network or file access, enforce a command allowlist or redact saved notes. See [policy](policy.md) for responsibilities outside the scripts.
