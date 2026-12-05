#!/usr/bin/env bash
# Read a migrate request's sealed result: migrate/tools/fetch_run.sh <run_id> <dir>
# <run_id> is the migrate-run workflow's run (SEC-034), which starts after the branch push's migrate run, or a
# migrate-sync run (INT-044).
# Results can carry tenant records, so the workflow seals every one (timeline/seal.sh) and prints
# it to the job log as base64. This unseals it with the private key (TIMELINE_KEY, kept in the private store,
# default /mnt/project-files/tenant-captures/.keys/timeline_key.pem) into <dir>/result.json. Never commit the result.
set -euo pipefail
run=${1:?usage: fetch_run.sh <run_id> <dir>}; dir=${2:?usage: fetch_run.sh <run_id> <dir>}; repo=${REPO:-ppearson83-hash/workday-data-map}
key=${TIMELINE_KEY:-/mnt/project-files/tenant-captures/.keys/timeline_key.pem}
job=$(gh api "repos/$repo/actions/runs/$run/jobs" --jq '.jobs[] | select(.name=="run-request" or .name=="sync") | .id')
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
gh api "repos/$repo/actions/jobs/$job/logs" | sed -E 's/^[0-9T:.Z-]+ //' | tr -d '\r' \
  | awk '/^MG-SEALED-END$/{f=0} f{print} /^MG-SEALED-BEGIN$/{f=1}' | base64 -d > "$tmp/s.cms"
test -s "$tmp/s.cms" || { echo "no sealed result in this run"; exit 1; }
openssl cms -decrypt -binary -inform DER -in "$tmp/s.cms" -inkey "$key" -out "$tmp/s.tar"
mkdir -p "$dir"; tar -C "$dir" --no-same-owner -xf "$tmp/s.tar"
ls "$dir"
