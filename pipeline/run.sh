#!/usr/bin/env bash
# Rebuild data/ (Parquet, Arrow, blueprint/*.json, manifest.json) and mcp/data/ from the first-stage catalog outputs,
# kb/snapshot/ and blueprint/. The raw exports that build the first stage are private (pipeline/sources.py, SEC-035).
# Setup: python3.13 -m venv .venv && .venv/bin/pip install -r requirements.lock && . .venv/bin/activate
# Check: python -m pytest
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
# First stage (SEC-035): the raw Workday exports are not in the repository. With PIPELINE_SOURCE_DIR pointing at
# them (the project's private store) build.py and apis.py rebuild the catalog tables; without it every later stage
# runs from the committed data/{tables,columns,relationships,domains,apis}.parquet.
SRC="${PIPELINE_SOURCE_DIR:-}"
"$PY" pipeline/sources.py clean   # only SOURCES.json may sit in pipeline/source/; fail before anything is rebuilt
state=3
if [ -n "$SRC" ]; then
  set +e; "$PY" pipeline/sources.py check "$SRC"; state=$?; set -e
  # Setting PIPELINE_SOURCE_DIR means "rebuild the first stage": a wrong path is an error, not a silent skip.
  if [ "$state" = 3 ]; then echo "PIPELINE_SOURCE_DIR=$SRC holds none of the exports named in pipeline/source/SOURCES.json" >&2; exit 1; fi
fi
if [ "$state" = 0 ]; then
  "$PY" pipeline/build.py "$SRC/workday_core_catalog.xlsx" data
  "$PY" pipeline/apis.py "$SRC/workday_api_operations.csv" data/tables.parquet data/apis.parquet
elif [ "$state" = 3 ]; then
  for f in tables columns relationships domains apis; do
    [ -f "data/$f.parquet" ] || { echo "data/$f.parquet is missing and the raw exports are not here to rebuild it" >&2; exit 1; }
  done
  echo "first stage skipped: the raw Workday exports are private (SEC-035) and PIPELINE_SOURCE_DIR is not set; using the committed data/{tables,columns,relationships,domains,apis}.parquet"
else
  exit 1
fi
# MAP-032: Workday's catalog descriptions never reach data/. Keep a private copy beside the exports for the local
# viewer, then describe every column in our own words from the catalog facts (idempotent on the committed file).
"$PY" pipeline/summaries.py apply data   # first, so a failed private write never leaves the catalog text in data/
if [ "$state" = 0 ]; then "$PY" pipeline/summaries.py originals "$SRC/workday_core_catalog.xlsx" "$SRC/catalog_descriptions.json"; fi
# Operation -> table links, scored and sourced (MAP-005): data/op_table_map.parquet, the data/op_unmapped.parquet
# worklist, and apis.parquet's tables rewritten from the map (KB links first, the name match only as a fallback).
# It reads only apis.parquet's own columns (name, segment, object, ...), so it runs the same with or without the first stage.
"$PY" pipeline/op_table_map.py data
# Knowledge bases: the pinned snapshot in kb/snapshot/ (refresh with python3 -m kb.refresh)
"$PY" pipeline/processes.py data
# MCP server bundle (mcp/data/map.json.gz): reads tables, columns, relationships, domains, apis and the snapshot
"$PY" mcp/build_bundle.py
# One chain dataset (MAP-007): data/chain.parquet from the bundle's chain rows plus the process links outside the
# chain files; process_tables/process_apis become views of it and processes gets its counts and grade from them
"$PY" pipeline/chain.py data
# L1 to L5 process model for the Process map tab (procmap.js): hierarchy, swimlanes, hand-offs, insights
"$PY" pipeline/process_model.py data
# MAP-008: Workday table -> blueprint table, from the HR, PSA and Finance crosswalks (Processes tab target table)
"$PY" pipeline/targets.py data
# MAP-022: printable manager task cards from the map (pipeline/manager_tasks.json lists the tasks)
"$PY" pipeline/task_cards.py data
"$PY" pipeline/worker_topics.py data
# Catalogue governance (TH-016): stable ids, tables in the map, read-only operations, severity and pillar shares,
# sourced thresholds, and a version bump for every change (backlog/health/catalogue_lock.json)
"$PY" pipeline/health_govern.py
# Health check catalogue: tenant-free definitions only (scrubbed, fails on any demo tenant capture text)
"$PY" pipeline/health_checks.py backlog/health/checks.json data health/catalogue.json
# What the private /health function imports (health/packs/index.mjs, health/catalogue.mjs): no fs at runtime
"$PY" pipeline/health_modules.py
# Coverage and evidence scorecard per area (MAP-003): stub flag, mapped API, KB listing, what was read live
"$PY" pipeline/coverage.py data
# MAP-018: the keyed assessment check catalogue (kb/library/assessment) for the explorer
"$PY" pipeline/checks.py data
# SEC-009: segregation-of-duties conflict matrix (groups that can both start and approve each PSA, HR and Finance BP)
"$PY" security/sod/build_matrix.py data
# MAP-019: request and response fields of the essential migration operations (Finance KB + api_fields/)
"$PY" pipeline/api_fields.py data
# MAP-009: what would feed each target column in a migration (web service field, Data Lake, RaaS, or nothing)
"$PY" pipeline/migration_coverage.py data
# MAP-016: which read-only operation to call for each migration table, in foreign-key order (no tenant call)
"$PY" pipeline/extraction_plan.py data
# MAP-012: Workday security domain -> sensitivity class -> target roles and policy (SEC-004, SEC-005)
"$PY" pipeline/security_crosswalk.py data
"$PY" pipeline/blueprint.py
"$PY" pipeline/to_arrow.py data
# Schema the explorer's plain-English SQL box sends to the model (AI-032): names, types, allowed values, no rows
"$PY" pipeline/nl2sql_schema.py
# MCP bundle count check
"$PY" mcp/test/duckdb_counts.py
"$PY" pipeline/manifest.py
