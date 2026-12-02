#!/usr/bin/env bash
# Copy a tenant-build run's sealed output into the private store: tenantbuild/fetch_run.sh <run_id> <store>
# Reads the sealed file from the job log (the "Print sealed" step), unseals it with the private key
# (TIMELINE_KEY, default /mnt/project-files/tenant-captures/.keys/timeline_key.pem) into <store>/<run_id>/.
set -euo pipefail
run=$1; store=$2; repo=${REPO:-ppearson83-hash/workday-data-map}
key=${TIMELINE_KEY:-/mnt/project-files/tenant-captures/.keys/timeline_key.pem}
job=$(gh api "repos/$repo/actions/runs/$run/jobs" --jq '.jobs[0].id')
tmp=$(mktemp -d)
gh api "repos/$repo/actions/jobs/$job/logs" | sed -E 's/^[0-9T:.Z-]+ //' | tr -d '\r' \
  | awk '/^TB-SEALED-END$/{f=0} f{print} /^TB-SEALED-BEGIN$/{f=1}' | base64 -d > "$tmp/s.cms"
openssl cms -decrypt -binary -inform DER -in "$tmp/s.cms" -inkey "$key" -out "$tmp/s.tar"
mkdir -p "$store/$run"; tar -C "$store/$run" --no-same-owner -xf "$tmp/s.tar"; rm -rf "$tmp"
ls "$store/$run"
