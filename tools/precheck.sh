#!/usr/bin/env bash
# Run the CI suites your branch will trigger, on your own machine, before you push (CI-007).
#
#   tools/precheck.sh            plan the suites like ci.yml does (branch vs origin/main), then run what runs locally
#   tools/precheck.sh --quick    static checks only (seconds): migration numbers, supply chain, architecture, plan
#   tools/precheck.sh --all      every suite, as on main
#   tools/precheck.sh --db-all   also every core database test (about 12 minutes, one after another)
#
# Commit first: the plan, like CI's, reads committed changes only, and the rebuild check needs a clean tree.
# Python: the packages in requirements.lock (pip install --require-hashes -r requirements.lock).
# Database suites need a Postgres 16 with pgvector on PGHOST/PGPORT/PGUSER/PGPASSWORD. The CI image:
#   docker run -d --name wdmap-pg -p 5432:5432 -e POSTGRES_PASSWORD=postgres \
#     pgvector/pgvector:0.8.0-pg16@sha256:a132765ec351c65111b5b675928a3a0515a466a40f97277329db8b8209ad8bc9
#   export PGHOST=localhost PGPORT=5432 PGUSER=postgres PGPASSWORD=postgres
# Without one, the database steps are listed as not run (never as passed).
# Suites that need their own toolchain (engine, act, psa-act, evals, fabric, leave, e2e, migrate, exit-drill) are listed with
# the workflow that runs them; CI still runs everything, and ci-gate stays the required check.
set -o pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
QUICK=0; ALL=0; DBALL=0
for a in "$@"; do
  case "$a" in
    --quick) QUICK=1 ;;
    --all) ALL=1 ;;
    --db-all) DBALL=1 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "unknown option $a (see --help)" >&2; exit 2 ;;
  esac
done

failed=(); passed=(); notrun=()
step() {  # step "name" command...
  local name="$1"; shift
  printf '\n== %s\n' "$name"
  local t0=$SECONDS
  if "$@"; then passed+=("$name ($((SECONDS - t0))s)"); else failed+=("$name"); fi
}

git fetch -q origin main 2>/dev/null || echo "(could not fetch origin/main; planning against the local copy)"
BASE=$(git merge-base origin/main HEAD) || { echo "no merge-base with origin/main (shallow clone? git fetch --unshallow origin)" >&2; exit 2; }
if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
  echo "note: shallow clone; tests/test_architecture.py reads commit trailers from history: git fetch --unshallow origin"
fi
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "note: uncommitted changes are not in the plan; commit them for a true pre-push check"
fi
if [ "$ALL" = 1 ]; then PLAN=$("$PY" .github/scripts/ci_plan.py plan --all 2>/dev/null)
else PLAN=$("$PY" .github/scripts/ci_plan.py plan "$BASE" HEAD 2>/dev/null); fi \
  || { echo "ci_plan.py could not plan this branch" >&2; exit 2; }
planned() { grep -qx "$1=true" <<<"$PLAN"; }
echo "Suites CI will run for this branch:"; grep '=true' <<<"$PLAN" | sed 's/=true//; s/^/  /' || echo "  (none beyond the cheap checks)"

# --- What every pull request gets (ci.yml plan, checks, architecture) ----------------------------------------
step "pattern matcher self-test" "$PY" .github/scripts/ci_plan.py test
step "migration numbers are unique" "$PY" .github/scripts/check_migrations.py
step "supply chain rules" bash .github/scripts/check_supply_chain.sh
step "architecture/modules.json" "$PY" .github/scripts/check_architecture.py
[ -f .github/scripts/test_shards.py ] && step "database test shards cover every file" \
  "$PY" .github/scripts/test_shards.py --check 4 blueprint/core/tests blueprint/finance/tests blueprint/psa/tests
if ! "$PY" .github/scripts/ci_plan.py fresh "$BASE" HEAD >/dev/null 2>&1; then
  echo; echo "note: this branch changes shared or generated files and lacks the latest main: merge origin/main" \
    "or the required status 'fresh' will be red"
fi

pg_up() { [ -n "${PGHOST:-}" ] && command -v psql >/dev/null && psql -X -q -d postgres -c 'select 1' >/dev/null 2>&1; }

if [ "$QUICK" = 0 ]; then
  # --- pipeline.yml: rebuild, drift, tests --------------------------------------------------------------------
  if planned pipeline; then
    if [ -n "$(git status --porcelain --untracked-files=all)" ]; then
      notrun+=("pipeline rebuild and drift (needs a clean tree: commit or stash first)")
    else
      rebuild() {
        "$PY" -m kb.validate --all --report-dir kb/reports >/dev/null && pipeline/run.sh >/dev/null \
          && "$PY" -m kb.reconcile --report-dir kb/reports >/dev/null || return 1
        local changed; changed=$(git status --porcelain --untracked-files=all)
        if [ -n "$changed" ]; then
          echo "the rebuild changed or created files; commit them (CI fails on this drift):"; echo "$changed"; return 1
        fi
      }
      step "pipeline: validate, rebuild and reconcile with no drift" rebuild
      # Without PGHOST the database tests skip themselves, as in the pipeline job.
      # test_hash_list_equals_masters compares with the private KB masters, which CI never has (it skips there).
      step "pipeline: pytest" env -u PGHOST -u PGPORT -u PGUSER -u PGPASSWORD -u PGDATABASE "$PY" -m pytest -q -p no:cacheprovider \
        --deselect kb/tests/test_snapshot.py::test_hash_list_equals_masters
      if command -v node >/dev/null; then
        publish() { node pipeline/publish.mjs >/dev/null && "$PY" pipeline/scan_public.py --kb kb/snapshot; }
        step "pipeline: publish boundary and tenant-data scan (SEC-003)" publish
        if [ -d node_modules ]; then step "pipeline: npm test" npm test --silent
        else notrun+=("pipeline: npm test (run npm ci first)"); fi
      else
        notrun+=("pipeline: publish boundary, scan and npm test (needs Node 22)")
      fi
    fi
  fi

  # --- backlog-light.yml ---------------------------------------------------------------------------------------
  if planned backlog-light; then
    step "backlog-light: backlog tool tests" "$PY" -m pytest -q -p no:cacheprovider backlog/tools tests/test_status_page.py
  fi

  # --- blueprint-schemas.yml -----------------------------------------------------------------------------------
  if planned blueprint-schemas || [ "$DBALL" = 1 ]; then
    if pg_up; then
      DB="precheck_$$"
      core_smoke() {
        psql -X -q -d postgres -c "create database $DB" || return 1
        trap 'psql -X -q -d postgres -c "drop database if exists $DB with (force)" >/dev/null 2>&1; exit 130' INT TERM
        local ok=0
        local rerun
        { blueprint/core/migrate.sh -d "$DB" >/dev/null && rerun=$(blueprint/core/migrate.sh -d "$DB") \
          && grep -q 'core migrations: 0 applied' <<<"$rerun" && blueprint/core/seed.sh -d "$DB" >/dev/null; } 2>/dev/null || ok=1
        psql -X -q -d postgres -c "drop database if exists $DB with (force)" >/dev/null
        return $ok
      }
      step "blueprint: core migrates twice and seeds" core_smoke
      collisions() {
        blueprint/check/run.sh >/dev/null || return 1
        git diff --quiet -- blueprint/check/ || { echo "blueprint/check/ is out of date: commit the rewritten report"; return 1; }
        if [ -f blueprint/psa/check_ownership.py ]; then
          "$PY" blueprint/psa/check_ownership.py --load >/dev/null || return 1
          git diff --quiet -- blueprint/psa/load_check.md || { echo "commit blueprint/psa/load_check.md"; return 1; }
        fi
      }
      step "blueprint: schemas load, collisions match the baseline, PSA ownership" collisions
      # The database test files this branch changed, plus every one in an area whose schema or core it changed.
      tests=()
      if [ "$DBALL" = 1 ]; then tests=(blueprint/core/tests)
      else
        while read -r f; do
          case "$f" in blueprint/*/tests/test_*.py) [ -f "$f" ] && tests+=("$f") ;; esac
        done < <(git diff --name-only "$BASE" HEAD)
      fi
      for area in finance psa; do
        if git diff --name-only "$BASE" HEAD | grep -q "^blueprint/$area/"; then tests+=("blueprint/$area/tests"); fi
      done
      if [ ${#tests[@]} -gt 0 ]; then
        step "blueprint: database tests (${tests[*]})" "$PY" -m pytest -q -p no:cacheprovider "${tests[@]}"
      fi
      if [ "$DBALL" = 0 ] && git diff --name-only "$BASE" HEAD | grep -q '^blueprint/core/'; then
        notrun+=("every core database test: CI runs them in 4 shards; locally tools/precheck.sh --db-all (~12 min)")
      fi
    else
      notrun+=("blueprint-schemas database steps (no Postgres on PGHOST: see the docker line in --help)")
    fi
  fi
fi

for s in engine act psa-act evals fabric leave e2e migrate exit-drill; do
  planned "$s" && notrun+=("$s: runs in CI (.github/workflows/$s.yml)")
done

printf '\n== Summary\n'
for p in "${passed[@]}"; do echo "  passed   $p"; done
for n in "${notrun[@]}"; do echo "  not run  $n"; done
for f in "${failed[@]}"; do echo "  FAILED   $f"; done
[ ${#failed[@]} -eq 0 ]
