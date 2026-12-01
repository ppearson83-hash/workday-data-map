#!/usr/bin/env bash
# Rebuild data/ and the MCP bundle from the source exports. Needs: pip install pandas openpyxl pyarrow duckdb
set -euo pipefail
cd "$(dirname "$0")/.."
python3 pipeline/build.py pipeline/source/workday_core_catalog.xlsx data
python3 pipeline/apis.py pipeline/source/workday_api_operations.csv data/tables.parquet data/apis.parquet
python3 pipeline/to_arrow.py data
# Knowledge bases from the research threads (copied into pipeline/source/kb/)
python3 pipeline/kb.py pipeline/source/kb/hr-kb pipeline/source/kb/finance-kb pipeline/source/kb/psa-kb data
python3 pipeline/blueprint.py
python3 pipeline/to_arrow.py data
python3 mcp/build_bundle.py
python3 mcp/test/duckdb_counts.py
