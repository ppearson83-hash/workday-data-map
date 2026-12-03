#!/usr/bin/env bash
# Make the INT-020 reference run's SFTP key (once, by the repository owner, on their own machine):
#   bash engine/host/new_key.sh
# It makes an ed25519 key in a private temporary folder, stores the private half as the INT_REF_SFTP_KEY secret of
# the integration-runs environment with the GitHub CLI, and deletes every local copy. Nobody, and no Claude session,
# sees it. The reference run derives the public half from the secret itself, so nothing is committed.
set -euo pipefail
repo="${REPO:-ppearson83-hash/workday-data-map}"
env_name="${INT_ENV:-integration-runs}"
tmp="$(mktemp -d)"; chmod 700 "$tmp"
trap 'rm -rf "$tmp"' EXIT
ssh-keygen -q -t ed25519 -N '' -C integration-reference-run -f "$tmp/key"
gh secret set INT_REF_SFTP_KEY --repo "$repo" --env "$env_name" < "$tmp/key"
echo "set INT_REF_SFTP_KEY in the $env_name environment; the next integration-run uses it"
