#!/usr/bin/env bash
# Read a migrate request's sealed result: migrate/tools/fetch_run.sh <run_id> <dir>
# inspect, discover and detail output carries tenant records, so the workflow seals it (timeline/seal.sh) and prints
# it to the job log as base64. This unseals it with the private key (TIMELINE_KEY, kept in the private store,
# default /mnt/project-files/tenant-captures/.keys/timeline_key.pem) into <dir>/result.json. Never commit the result.
set -euo pipefail
run=$1; dir=$2; repo=${REPO:-ppearson83-hash/workday-data-map}
key=${TIMELINE_KEY:-/mnt/project-files/tenant-captures/.keys/timeline_key.pem}
job=$(gh api "repos/$repo/actions/runs/$run/jobs" --jq '.jobs[] | select(.name=="run-request") | .id')
tmp=$(mktemp -d)
gh api "repos/$repo/actions/jobs/$job/logs" | sed -E 's/^[0-9T:.Z-]+ //' | tr -d '\r' \
  | awk '/^MG-SEALED-END$/{f=0} f{print} /^MG-SEALED-BEGIN$/{f=1}' | base64 -d > "$tmp/s.cms"
openssl cms -decrypt -binary -inform DER -in "$tmp/s.cms" -inkey "$key" -out "$tmp/s.tar"
mkdir -p "$dir"; tar -C "$dir" --no-same-owner -xf "$tmp/s.tar"; rm -rf "$tmp"
ls "$dir"
