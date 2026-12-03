#!/usr/bin/env bash
# Seal a folder for the trip out of GitHub Actions: timeline/seal.sh <dir> <out.cms>
# The repository is public, so an Actions artifact can be downloaded by any signed-in GitHub user while it lasts.
# Everything a tenant run uploads is first tarred and encrypted (CMS, AES-256) to timeline/recipient.pem. Only the
# private key in the private store can open it (python3 timeline/tl.py unseal). The plain folder is then deleted.
#
# SEC-045: the size of the sealed file is public too (the artifact listing, the upload log, a base64 copy in a job
# log), and it grows with what was read, so it would hint at tenant counts. The tar is padded with zero bytes to the
# next size band before it is encrypted: 64 KiB, 256 KiB, 1 MiB, 4 MiB, 16 MiB, 64 MiB, 256 MiB, 1 GiB, then whole
# GiB. tar stops at its end-of-archive marker, so every unsealer (tl.py unseal, assessment fetch_pull.sh, migrate and
# tenantbuild fetch_run.sh, capture fetch_artifact.sh) skips the padding with no change. The log line names the band, never the byte count.
set -euo pipefail
dir=$1; out=$2; cert=${SEAL_CERT:-$(dirname "$0")/recipient.pem}
(cd "$dir" && tar -cf - -- *) > "$out.tar"
size=$(wc -c < "$out.tar")
band=65536
while [ "$band" -lt "$size" ] && [ "$band" -lt 1073741824 ]; do band=$((band * 4)); done
if [ "$size" -gt "$band" ]; then band=$(( (size + 1073741823) / 1073741824 * 1073741824 )); fi
truncate -s "$band" "$out.tar"
openssl cms -encrypt -binary -aes256 -outform DER -in "$out.tar" -out "$out" "$cert"
rm -f "$out.tar"; rm -rf "$dir"
if [ "$band" -ge 1073741824 ]; then echo "sealed, size band $((band / 1073741824)) GiB"
elif [ "$band" -ge 1048576 ]; then echo "sealed, size band $((band / 1048576)) MiB"
else echo "sealed, size band $((band / 1024)) KiB"; fi
