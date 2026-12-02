#!/usr/bin/env bash
# Seal a folder for the trip out of GitHub Actions: timeline/seal.sh <dir> <out.cms>
# The repository is public, so an Actions artifact can be downloaded by any signed-in GitHub user while it lasts.
# Everything a tenant run uploads is first tarred and encrypted (CMS, AES-256) to timeline/recipient.pem. Only the
# private key in the private store can open it (python3 timeline/tl.py unseal). The plain folder is then deleted.
set -euo pipefail
dir=$1; out=$2; cert=${SEAL_CERT:-$(dirname "$0")/recipient.pem}
(cd "$dir" && tar -cf - -- *) > "$out.tar"
openssl cms -encrypt -binary -aes256 -outform DER -in "$out.tar" -out "$out" "$cert"
rm -f "$out.tar"; rm -rf "$dir"
echo "sealed $(wc -c < "$out") bytes"
