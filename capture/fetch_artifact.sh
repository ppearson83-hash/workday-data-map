#!/usr/bin/env bash
# Copy a capture workflow run's artifact into the private store: capture/fetch_artifact.sh <run_id> <store>
# Unseals into <store>/bulk/<run_id>/ with the private key (TIMELINE_KEY, default <store>/../.keys/timeline_key.pem) and
# deletes the artifact from GitHub afterwards (it only existed to carry the files).
set -euo pipefail
run=$1; store=$2; repo=${REPO:-ppearson83-hash/workday-data-map}
id=$(gh api "repos/$repo/actions/runs/$run/artifacts" --jq '.artifacts[0].id')
tmp=$(mktemp -d); gh api "repos/$repo/actions/artifacts/$id/zip" > "$tmp/a.zip"
key=${TIMELINE_KEY:-$store/../.keys/timeline_key.pem}
python3 -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extract('capture.cms', sys.argv[2])" "$tmp/a.zip" "$tmp"
openssl cms -decrypt -binary -inform DER -in "$tmp/capture.cms" -inkey "$key" -out "$tmp/capture.tar"
mkdir -p "$store/bulk/$run"; tar -C "$store/bulk/$run" --no-same-owner -xf "$tmp/capture.tar"
python3 - "$store/bulk/$run" <<'P'
import gzip, hashlib, json, os, sys
d = sys.argv[1]; m = json.load(open(os.path.join(d, "manifest.json"))); bad = 0
for it in m["items"]:
    for p in it.get("parts", []):
        blob = gzip.open(os.path.join(d, p["file"])).read()
        if hashlib.sha256(blob).hexdigest() != p["sha256"] or blob.count(b"\n") != p["row_count"]:
            bad += 1; print("MISMATCH", p["file"])
print(json.dumps({"items": len(m["items"]), "ok": sum(i["status"] == "ok" for i in m["items"]), "bad_parts": bad}))
sys.exit(1 if bad else 0)
P
gh api -X DELETE "repos/$repo/actions/artifacts/$id" && rm -rf "$tmp"
