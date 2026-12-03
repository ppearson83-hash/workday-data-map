#!/usr/bin/env bash
# AI-028: the row-count comparison shared by blueprint/core/upgrade_check.sh and blueprint/core/supabase/check.sh,
# so the two cannot drift. Run from the repo root:
#   blueprint/core/upgrade_compare.sh <before> <after> "<new migration files>"
# before/after hold "table count" lines (sorted). Prints "table before after" for every table, tagged:
#   CHANGED                              an existing table gained or lost rows (the caller fails)
#   grew (upgrade_growth.csv)            a NEW migration declared that growth in blueprint/core/upgrade_growth.csv
#   policy (reloaded from repo files)    one of POLICY_TABLES: migrate.sh reloads them from blueprint/core/policy on
#                                        every run (the autonomy policy, the column classes from the sensitivity
#                                        register), so they follow repo files, not migrations
# Exits 1 when any line is CHANGED, 2 on a usage or input error (so callers can tell the two apart).
set -euo pipefail
BEFORE="$(realpath "$1")"; AFTER="$(realpath "$2")"; NEW_MIGS="${3:-}"
cd "$(dirname "$0")/../.."   # upgrade_growth.csv is read from the repo root, wherever this is called from
# Tables written only by the policy loaders in blueprint/core/policy/*.sql (core_load_autonomy_policy,
# core_load_catalog_classes); tests/test_upgrade_policy_tables.py keeps this list in step with those loaders.
POLICY_TABLES="autonomy_agent_ceiling autonomy_command autonomy_rule catalog_column_class"
grow=""
for m in $NEW_MIGS; do
  grow="$grow $(awk -F, -v m="$m" 'NR > 1 && $1 == m {print $2}' blueprint/core/upgrade_growth.csv 2>/dev/null | tr '\n' ' ')"
done
[ -f "$BEFORE" ] && [ -f "$AFTER" ] || { echo "upgrade_compare.sh: missing count file" >&2; exit 2; }
joined="$(join --check-order -a1 -a2 -e0 -o 0,1.2,2.2 "$BEFORE" "$AFTER")" || { echo "upgrade_compare.sh: join failed (unsorted input?)" >&2; exit 2; }
printf '%s\n' "$joined" | awk -v grow="$grow" -v policy="$POLICY_TABLES" '
  BEGIN { n = split(grow, g, " "); for (i = 1; i <= n; i++) ok[g[i]] = 1
          n = split(policy, p, " "); for (i = 1; i <= n; i++) pol[p[i]] = 1 }
  { tag = ""
    if ($2 != $3 && ($1 in pol)) tag = "   policy (reloaded from repo files)"
    else if ($2 != $3 && $2 != 0) tag = ($3 > $2 && ($1 in ok)) ? "   grew (upgrade_growth.csv)" : "   CHANGED"
    print $0 tag
    if (tag == "   CHANGED") bad = 1 }
  END { exit bad }'
