#!/usr/bin/env bash
# CI-004 refresh bot, step 1 (no secrets): merge origin/main into the checked-out pull request and rebuild what the
# pipeline generates, the same routine a thread runs by hand (CI_GATE.md, "Behind main").
# Conflicts in generated files (data/, mcp/data/, mcp/test/expected_counts.json, kb/reports/) take main's copy, or
# follow main's delete, and the rebuild below regenerates them from the merged sources. A conflict anywhere else
# needs a person: the script lists the files in $GITHUB_OUTPUT (conflicts=) and exits 1.
set -euo pipefail
cd "$(dirname "$0")/../.."
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git fetch -q --no-tags origin main
generated() { case "$1" in data/*|mcp/data/*|mcp/test/expected_counts.json|kb/reports/*) return 0 ;; *) return 1 ;; esac; }

if ! git merge -q --no-edit origin/main; then
  bad=()
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if generated "$f"; then
      if git cat-file -e "origin/main:$f" 2>/dev/null; then git checkout -q --theirs -- "$f" && git add -- "$f"
      else git rm -q -- "$f"; fi
    else
      bad+=("$f")
    fi
  done < <(git diff --name-only --diff-filter=U)
  if [ "${#bad[@]}" -gt 0 ]; then
    echo "::error title=Refresh bot::Merging main conflicts in files a person must resolve: ${bad[*]}"
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "conflicts=${bad[*]}" >> "$GITHUB_OUTPUT"
    git merge --abort
    exit 1
  fi
  git commit -q --no-edit
fi

pipeline/run.sh
python -m kb.validate --all --report-dir kb/reports
python -m kb.reconcile --report-dir kb/reports
git add -A -- $(ls -d data mcp/data mcp/test/expected_counts.json kb/reports 2>/dev/null)
git diff --cached --quiet || git commit -q -m 'Rebuild generated data after merging main (refresh bot, CI-004)'
echo "Refreshed: $(git log --oneline -1)"
