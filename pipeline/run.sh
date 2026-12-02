#!/usr/bin/env bash
# Rebuild data/ (Parquet, Arrow, blueprint.json, manifest.json) and mcp/data/ from pipeline/source/, kb/snapshot/ and blueprint/.
# Setup: python3.13 -m venv .venv && .venv/bin/pip install -r requirements.lock && . .venv/bin/activate
# Check: python -m pytest
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
"$PY" pipeline/build.py pipeline/source/workday_core_catalog.xlsx data
"$PY" pipeline/apis.py pipeline/source/workday_api_operations.csv data/tables.parquet data/apis.parquet
# Operation -> table links, scored and sourced (MAP-005): data/op_table_map.parquet, the data/op_unmapped.parquet
# worklist, and apis.parquet's tables rewritten from the map (KB links first, the name match only as a fallback)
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
"$PY" pipeline/blueprint.py
"$PY" pipeline/to_arrow.py data
# Schema the explorer's plain-English SQL box sends to the model (AI-032): names, types, allowed values, no rows
"$PY" pipeline/nl2sql_schema.py
# MCP bundle count check
"$PY" mcp/test/duckdb_counts.py
"$PY" pipeline/manifest.py
