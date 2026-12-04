#!/usr/bin/env bash
# CI-004 refresh bot, step 1 (no secrets). Usage: refresh_merge.sh PR_CHECKOUT MAIN_SHA
# Runs from main's checkout against the pull request's checkout: merges MAIN_SHA in and rebuilds what the pipeline
# generates, the routine a thread runs by hand (CI_GATE.md, "Behind main").
# Conflicts in the shared registers (architecture/modules.json, security/sensitivity/register.csv) are merged row by
# row by merge_registers.py (CI-006); one it cannot merge stays a conflict. Conflicts in generated files (`generated`
# in .github/ci/suites.json) take main's copy, or follow main's delete, and the rebuild regenerates them from the
# merged sources. A conflict anywhere else needs a person: the files go to
# $GITHUB_OUTPUT (conflicts=) and the script exits 1. So does a rebuild that changes anything but generated files.
set -euo pipefail
TOOLS=$(cd "$(dirname "$0")" && pwd)
outside() { python3 "$TOOLS/ci_plan.py" outside-generated; }
cd "$1"
MAIN_SHA=$2
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git fetch -q --no-tags origin "$MAIN_SHA"

if ! git merge -q --no-edit "$MAIN_SHA"; then
  python3 "$TOOLS/merge_registers.py" || true
  conflicted=$(git diff --name-only --diff-filter=U)
  if bad=$(outside <<<"$conflicted"); then
    while IFS= read -r f; do
      [ -n "$f" ] || continue
      if git cat-file -e "$MAIN_SHA:$f" 2>/dev/null; then git checkout -q --theirs -- "$f" && git add -- "$f"
      else git rm -q -- "$f"; fi
    done <<<"$conflicted"
    git commit -q --no-edit
  else
    echo "::error title=Refresh bot::Merging main conflicts in files a person must resolve: $(echo $bad)"
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "conflicts=$(echo $bad)" >> "$GITHUB_OUTPUT"
    git merge --abort
    exit 1
  fi
fi

# Packages as main's merge pinned them, then the same rebuild the pipeline drift check expects.
pip install -q --require-hashes -r requirements.lock
pipeline/run.sh
python -m kb.validate --all --report-dir kb/reports
python -m kb.reconcile --report-dir kb/reports
git add -A
if ! extra=$(git diff --cached --name-only --no-renames | outside); then
  echo "::error title=Refresh bot::The rebuild changed files that are not generated: $(echo $extra)"
  exit 1
fi
git diff --cached --quiet || git commit -q -m 'Rebuild generated data after merging main (refresh bot, CI-004)'
echo "Refreshed: $(git log --oneline -1)"
