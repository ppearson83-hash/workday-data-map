#!/usr/bin/env bash
# SEC-018: fail if a workflow uses an action by tag or branch, or a lock file lost its hashes.
# Every remote 'uses:' must name a 40-character commit SHA with the version in a comment:
#   uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0
# Local reusable workflows (uses: ./.github/workflows/x.yml) and docker images by digest are allowed.
set -euo pipefail
cd "$(dirname "$0")/../.."
bad=0
while IFS= read -r hit; do
  file=${hit%%:*}; rest=${hit#*:}; line=${rest%%:*}; text=${rest#*:}
  ref=$(sed -E 's/^[[:space:]-]*uses:[[:space:]]*//; s/[[:space:]]*#.*$//; s/["'"'"']//g' <<<"$text")
  case "$ref" in
    ./*) continue ;;
    docker://*@sha256:*) continue ;;
  esac
  if ! grep -qE '^[^@]+@[0-9a-f]{40}$' <<<"$ref"; then
    echo "::error file=$file,line=$line::'$ref' is not pinned to a 40-character commit SHA"; bad=1
  elif ! grep -qE '#[[:space:]]*v?[0-9]' <<<"$text"; then
    echo "::error file=$file,line=$line::'$ref' needs its version in a comment, e.g. # v4.4.0"; bad=1
  fi
done < <(grep -nE '^[[:space:]-]*uses:' .github/workflows/*.y*ml /dev/null | sed -E 's/^([^:]+):([0-9]+):/\1:\2:/')

for lock in requirements.lock engine/requirements.lock; do
  [ -f "$lock" ] || continue
  # every 'name==version' entry must be followed by at least one --hash line
  missing=$(awk '/^[A-Za-z0-9_.-]+==/{ if (pin && !h) print pin; pin=$1; h=0; next } /--hash=sha256:/{h=1} END{ if (pin && !h) print pin }' "$lock")
  if [ -n "$missing" ]; then
    echo "::error file=$lock::entries without --hash (run python3 .github/scripts/hash_lock.py $lock): $(echo $missing)"; bad=1
  fi
done

# service and container images must be pinned by digest
if grep -nE '^[[:space:]]*image:' .github/workflows/*.y*ml | grep -v '@sha256:[0-9a-f]\{64\}'; then
  echo "::error::a workflow image is not pinned by @sha256 digest"; bad=1
fi

# installs in workflows must be hash-checked
if grep -nE 'pip install' .github/workflows/*.y*ml | grep -v -- '--require-hashes'; then
  echo "::error::a workflow runs pip install without --require-hashes"; bad=1
fi
if grep -nE '(^|[^a-z])npm (i|install)( |$)|npx --yes' .github/workflows/*.y*ml; then
  echo "::error::a workflow installs npm packages outside package-lock.json (use npm ci)"; bad=1
fi
# SEC-013 / MAP-010: self-hosted front-end files must match the hashes recorded when they were built (vendor/duckdb-build)
for dir in vendor/duckdb vendor/fonts; do
  [ -f "$dir/manifest.json" ] || { echo "::error file=$dir/manifest.json::missing; rebuild with vendor/duckdb-build"; bad=1; continue; }
  if ! listing=$(python3 -c 'import json,sys; [print(k, v) for k, v in json.load(open(sys.argv[1]))["files"].items()]' "$dir/manifest.json") || [ -z "$listing" ]; then
    echo "::error file=$dir/manifest.json::cannot read the file hashes"; bad=1; listing=""
  fi
  while read -r f h; do
    [ -n "$f" ] || continue
    got=$(sha256sum "$dir/$f" 2>/dev/null | cut -d' ' -f1 || true)
    [ "$got" = "$h" ] || { echo "::error file=$dir/$f::sha256 ${got:-missing} does not match $dir/manifest.json ($h); rebuild with vendor/duckdb-build"; bad=1; }
  done <<< "$listing"
  for f in "$dir"/*; do
    n=${f#$dir/}; [ "$n" = manifest.json ] && continue
    grep -q "^$n " <<< "$listing" || { echo "::error file=$f::not listed in $dir/manifest.json"; bad=1; }
  done
done
# MAP-010: the explorer loads nothing from another origin: no external stylesheet, and a CSP that names only 'self'
if grep -niE "<link[^>]+href=[\"']?(https?:)?//" index.html design/src/*.html; then echo "::error file=index.html::external <link> (self-host it, MAP-010)"; bad=1; fi
# Every source in every CSP header must be a quoted keyword ('self', 'none', ...), blob: or data:; a host, scheme or
# wildcard is another origin.
if python3 - <<'PY'; then :; else echo "::error file=pipeline/publish.json::a Content-Security-Policy names another origin (MAP-010)"; bad=1; fi
import json, sys
bad = []
for rule, hdrs in json.load(open('pipeline/publish.json'))['headers'].items():
    for k, v in hdrs.items():
        if k.lower() != 'content-security-policy': continue
        for d in filter(None, (x.strip() for x in v.split(';'))):
            for src in d.split()[1:]:
                if not (src.startswith("'") or src in ('blob:', 'data:')): bad.append(f'{rule}: {d.split()[0]} {src}')
print('\n'.join(bad)); sys.exit(1 if bad else 0)
PY
# no page may load a script from another origin
if grep -niE "<script[^>]+src=[\"']?(https?:)?//" index.html design/src/*.html; then echo "::error file=index.html::external script tag (self-host it, SEC-013)"; bad=1; fi
if grep -nE "(from|import)[[:space:]]*\(?[[:space:]]*[\"'](https?:)?//" app.js design/src/*.mjs; then echo "::error file=app.js::module imported from another origin (self-host it, SEC-013)"; bad=1; fi

[ "$bad" = 0 ] && echo "supply chain check: all actions pinned by SHA, lock files hashed, installs hash-checked"
exit "$bad"
