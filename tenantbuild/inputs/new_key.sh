#!/usr/bin/env bash
# Make the Tenant Build input key pair (TB-011). The repository owner runs this once, on their own machine:
#   bash tenantbuild/inputs/new_key.sh
# It writes the public certificate to tenantbuild/inputs/recipient.pem (commit it), stores the private key as the
# TB_INPUT_KEY secret of the main-only `tenant-write` environment with the GitHub CLI, then deletes every local copy
# of the private key. Nobody else, and no Claude session, ever sees the private key. Rerunning it replaces the pair:
# files sealed to the old certificate can no longer be opened, so reseal them.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="${REPO:-ppearson83-hash/workday-data-map}"
env_name="${TB_INPUT_ENV:-tenant-write}"
tmp="$(mktemp -d)"; chmod 700 "$tmp"
trap 'rm -rf "$tmp"' EXIT
openssl req -x509 -newkey rsa:4096 -nodes -days 1825 -subj "/CN=tenant-build-inputs" \
  -keyout "$tmp/key.pem" -out "$tmp/recipient.pem" 2>/dev/null
gh secret set TB_INPUT_KEY --repo "$repo" --env "$env_name" < "$tmp/key.pem"
# only once the secret holds the new key does the new certificate replace the old one
mv "$tmp/recipient.pem" "$here/recipient.pem"
echo "wrote $here/recipient.pem and set TB_INPUT_KEY in the $env_name environment; commit recipient.pem"
