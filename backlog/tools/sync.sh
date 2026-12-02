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
  echo "CONFLICT: resolve these, then commit by hand:"; git diff --name-only --diff-filter=U; exit 1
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
