#!/usr/bin/env bash
# Rebuild data/ (Parquet, Arrow, manifest.json) from pipeline/source/.
# Setup: python3.13 -m venv .venv && .venv/bin/pip install -r requirements.lock && . .venv/bin/activate
# Check: python -m pytest
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${PYTHON:-}" ] && [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; fi
PY="${PYTHON:-python3}"
"$PY" pipeline/build.py pipeline/source/workday_core_catalog.xlsx data
"$PY" pipeline/apis.py pipeline/source/workday_api_operations.csv data/tables.parquet data/apis.parquet
"$PY" pipeline/to_arrow.py data
"$PY" pipeline/manifest.py
