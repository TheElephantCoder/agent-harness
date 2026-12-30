# Skills

A skill contains reusable project instructions in `SKILL.md`. See [research-first](research-first/SKILL.md), [performance](performance/SKILL.md), [security-guard](security-guard/SKILL.md) and [memory-sync](memory-sync/SKILL.md). Each [adapter](../docs/adapters.md) determines how these instructions reach the tool.

## Add a local skill

Create `my-skill/SKILL.md` with a name and description.

```markdown
---
name: my-skill
description: Check route changes against the redirect fixtures.
---

Run the routing tests and report which redirect case failed.
```

```bash
harness skill add --path ./my-skill
harness skill info my-skill
harness skill lint my-skill
harness skill verify my-skill
```

Review third-party instructions and scripts before adding them. A matching pin only confirms the file matches its recorded content. Check installed adapter copies separately.
