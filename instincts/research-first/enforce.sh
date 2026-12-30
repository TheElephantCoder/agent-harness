#!/usr/bin/env bash
# Optional single-input plan check
set -euo pipefail
INPUT=$(cat)
# A visible entry is enough. Contents and approval are not checked.
if [ -d "research/plans" ] && [ "$(ls -1 research/plans 2>/dev/null | wc -l)" -gt 0 ]; then
  exit 0
fi
# Count file_path matches in this input only.
FILE_COUNT=$(echo "$INPUT" | grep -oE '"file_path"[^,]*' | wc -l | tr -d ' ' || true)
if [ "$FILE_COUNT" -gt 2 ]; then
  echo "[harness:research-first] Blocked: multiple file paths without a visible research/plans/ entry" >&2
  echo "Create research/findings/<topic>.md + research/plans/<task>.md first. See skills/research-first/SKILL.md" >&2
  exit 2
fi
exit 0
