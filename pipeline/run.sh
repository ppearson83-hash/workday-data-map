#!/usr/bin/env bash
# Rebuild data/ from the source exports. Needs: pip install pandas openpyxl pyarrow
set -euo pipefail
cd "$(dirname "$0")/.."
python3 pipeline/build.py pipeline/source/workday_core_catalog.xlsx data
python3 pipeline/apis.py pipeline/source/workday_api_operations.csv data/tables.parquet data/apis.parquet
python3 pipeline/to_arrow.py data
