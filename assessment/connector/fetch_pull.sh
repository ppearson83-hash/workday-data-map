#!/usr/bin/env bash
# ASM-023: fetch one gated assessment pull out of GitHub into the private project store.
#   assessment/connector/fetch_pull.sh <assessment-pull run id> [store root, default /mnt/project-files/assessment-pulls]
# Stage 2 (assessment-pull.yml) uploads one sealed file as a 7-day artifact. This downloads it, unseals it with the
# private key (TIMELINE_KEY, default /mnt/project-files/tenant-captures/.keys/timeline_key.pem) into
# <store root>/<run id>/, and deletes the artifact from GitHub afterwards (it only existed to carry the files).
# The store root must be outside every git work tree: the folder holds tenant data and findings. Never commit it.
# It prints file names only. Then run: python3 assessment/connector/run_local.py <store root>/<run id>
# Find the run id (stage 2 runs are listed under main):
#   gh api "repos/OWNER/REPO/actions/workflows/assessment-pull.yml/runs?per_page=5" --jq '.workflow_runs[]|[.id,.created_at,.conclusion]'
set -euo pipefail
run=$1; root=${2:-/mnt/project-files/assessment-pulls}; repo=${REPO:-ppearson83-hash/workday-data-map}
case "$run" in ''|*[!0-9]*) echo "usage: fetch_pull.sh <run id> [store root]" >&2; exit 2;; esac
mkdir -p "$root"
if git -C "$root" rev-parse --show-toplevel >/dev/null 2>&1; then
  echo "refused: $root is inside a git work tree; pick a folder git does not track" >&2; exit 1; fi
dest="$root/$run"
if [ -e "$dest" ]; then echo "refused: $dest already exists (this run was fetched before)" >&2; exit 1; fi
key=${TIMELINE_KEY:-/mnt/project-files/tenant-captures/.keys/timeline_key.pem}
id=$(gh api "repos/$repo/actions/runs/$run/artifacts" --jq '[.artifacts[]|select(.name|startswith("assessment-pull-"))][0].id')
if [ -z "$id" ] || [ "$id" = null ]; then echo "no assessment-pull artifact on run $run (expired, fetched before, or the run handed nothing over)" >&2; exit 1; fi
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
gh api "repos/$repo/actions/artifacts/$id/zip" > "$tmp/a.zip"
python3 -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extract('assessment-pull.cms', sys.argv[2])" "$tmp/a.zip" "$tmp"
openssl cms -decrypt -binary -inform DER -in "$tmp/assessment-pull.cms" -inkey "$key" -out "$tmp/pull.tar"
mkdir -p "$tmp/x"; tar -C "$tmp/x" --no-same-owner -xf "$tmp/pull.tar"
chmod 700 "$tmp/x"; mv "$tmp/x" "$dest"
# The artifact is deleted only once the files are in the store.
gh api -X DELETE "repos/$repo/actions/artifacts/$id"
(cd "$dest" && find . -type f | sed 's|^\./||' | sort)
if [ -f "$dest/refused.txt" ] || [ -f "$dest/failed.txt" ]; then echo "the pull did not complete: read refused.txt or failed.txt in $dest"; exit 1; fi
echo "fetched into $dest; the artifact is deleted"
