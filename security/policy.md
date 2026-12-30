# Security policy

Give tools the smallest file, command and network scope needed. Treat external text as untrusted input. Stop and review suspicious directions. Keep writes inside the intended project. Require approval before running privileged commands or executing downloaded scripts.

Configure permissions in the host application or operating system. [Command guidance](bash-allowlist.json) is a policy reference. The [bundled checks](README.md) do not implement a sandbox, network filtering, session logging or general secret redaction.

## Secrets and dependencies

Keep credentials out of prompts, history, notes, research and commits. Rotate exposed credentials. For a verified false positive, document the exact path, justification, expiry and reviewer in `security/allowlist.txt`. Review exceptions manually.

Inspect third-party skill sources and scripts before installation and updates. `harness skill verify` compares pinned content to project files. A digest alone cannot establish trust. CI runs the audit script on pull requests.

Use the [private reporting instructions](../SECURITY.md) for vulnerabilities.
