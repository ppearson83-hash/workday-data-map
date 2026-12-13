"""AI-047: each view's key in nl2sql/server.mjs (KEYS) names exactly one row of today's data."""
import json
import re
import subprocess
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "pipeline"))
from nl2sql_schema import VIEWS  # noqa: E402


def keys():
    out = subprocess.run(["node", "--input-type=module", "-e",
                          "import { KEYS } from './nl2sql/server.mjs'; console.log(JSON.stringify(KEYS));"],
                         cwd=ROOT, check=True, capture_output=True, text=True)
    return json.loads(out.stdout)


@pytest.mark.parametrize("view", sorted(VIEWS))
def test_key_is_unique(view):
    k = keys()[view]
    f = ROOT / "data" / (VIEWS[view][0] + ".parquet")
    cols = ", ".join(f'"{c}"' for c in k)
    rows, distinct = duckdb.connect().execute(f"select count(*), count(distinct ({cols})) from read_parquet('{f}')").fetchone()
    assert rows == distinct, f"{view}: key ({cols}) is not unique: {rows} rows, {distinct} distinct"
