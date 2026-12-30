#!/usr/bin/env bash
# Read the project notes written by harness memory sync.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
echo "[harness:session-start] Hydrating memory..."
if [ -f "$ROOT/MEMORY.md" ]; then
  head -n 200 "$ROOT/MEMORY.md"
elif [ -f "$ROOT/memory/MEMORY.md" ]; then
  head -n 200 "$ROOT/memory/MEMORY.md"
else
  echo "[harness] no MEMORY.md yet"
fi
if [ -f "$ROOT/memory/tiers/hot.md" ]; then
  head -n 100 "$ROOT/memory/tiers/hot.md"
fi
echo "[harness:session-start] done"
