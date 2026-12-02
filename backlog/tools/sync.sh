#!/usr/bin/env bash
# Merge main into the status branch safely, then rebuild. Stops on any conflict
# so conflict markers are never committed. Usage: backlog/tools/sync.sh "commit message"
set -euo pipefail
cd "$(dirname "$0")/../.."
git fetch -q origin main
# Commit local edits first, so the merge cannot refuse to start because of them.
git add -A
git diff --cached --quiet || git commit -q -m "${1:-Backlog: sync}

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01Pssh9o2bsAFJcvtDaad9mj"
if ! git merge --no-edit origin/main >/dev/null 2>&1; then
  # Generated files are rebuilt below, so a conflict in them alone is safe to settle here.
  GEN='^(BACKLOG\.md|backlog\.json|backlog/MODULES\.md|backlog/status/status\.json|backlog/open_prs\.json|backlog/decisions/PACK\.md|backlog/decisions/pack\.html|backlog/decisions/pack\.json)$'
  # Area files: a conflict made only of status lines keeps our status.
  AREAS=$(git diff --name-only --diff-filter=U | grep -E '^backlog/areas/.*\.json$' || true)
  if [ -n "$AREAS" ] && python3 backlog/tools/keep_ours_status.py $AREAS; then git add $AREAS; fi
  if git diff --name-only --diff-filter=U | grep -Evq "$GEN"; then
    echo "CONFLICT: resolve these, then commit by hand:"; git diff --name-only --diff-filter=U; exit 1
  fi
  git diff --name-only --diff-filter=U | xargs git checkout --ours --
  git add -A
  git commit -q -m "Merge origin/main into status branch

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01Pssh9o2bsAFJcvtDaad9mj"
  python3 backlog/build_backlog.py >/dev/null
fi
python3 backlog/tools/st.py pr sync >/dev/null
if grep -rIl '^<<<<<<< ' --include='*.md' --include='*.json' --include='*.py' . >/dev/null 2>&1; then
  echo "Conflict markers found:"; grep -rIl '^<<<<<<< ' --include='*.md' --include='*.json' --include='*.py' .; exit 1
fi
git add -A
git diff --cached --quiet || git commit -q -m "${1:-Backlog: sync}

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01Pssh9o2bsAFJcvtDaad9mj"
git push -q -u origin claude/project-thread-js90av
git log --oneline -1
