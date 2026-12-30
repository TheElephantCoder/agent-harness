#!/usr/bin/env bash
# security/audit.sh: check selected files for secret patterns
set -euo pipefail
STAGED=false
if [[ "${1:-}" == "--staged" ]]; then STAGED=true; fi

PATTERN='(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{36}|gho_[A-Za-z0-9]{36}|BEGIN PRIVATE KEY|AWS_SECRET_ACCESS_KEY|AKIA[0-9A-Z]{16})'

files=$(mktemp)
trap 'rm -f "$files"' EXIT
if $STAGED; then
  # Read the indexed blob, even if the working file was edited or removed.
  git diff --cached --raw --no-abbrev --no-renames --diff-filter=ACMT -z > "$files"
elif git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git ls-files -z > "$files"
else
  find . \( -name "*.md" -o -name "*.ts" -o -name "*.py" \) -type f -print0 > "$files"
fi

SKIP='(^|/)(security/(audit\.sh|policy\.md|README\.md)$|guard\.sh$|skills/|docs/|\.harness/|\.kiro/)'
FOUND=false
while IFS= read -r -d '' item; do
  if $STAGED; then
    IFS=' ' read -r oldmode mode oldid blob status <<< "$item"
    IFS= read -r -d '' f
    [[ "$mode" == 160000 ]] && continue
  else
    f=$item
    [[ -f "$f" && ! -L "$f" ]] || continue
  fi
  [[ "$f" =~ $SKIP ]] && continue
  if $STAGED; then
    # Consume all input so early matches cannot trigger SIGPIPE.
    if git cat-file blob "$blob" | grep -E "$PATTERN" >/dev/null; then
      :
    else
      codes=("${PIPESTATUS[@]}")
      if [[ "${codes[0]}" != 0 || "${codes[1]}" != 1 ]]; then
        echo "[audit] cannot read indexed file: $f" >&2
        exit 2
      fi
      continue
    fi
  elif grep -Eq "$PATTERN" -- "$f"; then
    :
  else
    [[ $? == 1 ]] && continue
    exit 2
  fi
  if [[ -f security/allowlist.txt ]] && FILE_NAME="$f" awk -F ' — ' '$1 == ENVIRON["FILE_NAME"] && !/^#/ {ok=1} END {exit !ok}' security/allowlist.txt; then
    printf '[audit] allowlisted: %q\n' "$f"
  else
    printf '[audit] found possible secret in %q\n' "$f" >&2
    FOUND=true
  fi
done < "$files"

if $FOUND; then
  echo "[audit] blocked: remove secrets or add to security/allowlist.txt with justification" >&2
  exit 1
fi
echo "[audit] ✔ clean"
