"""AI-010: the database copy of the column classes is generated from security/sensitivity/register.csv and kept fresh."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_catalog_classes_sql_is_fresh():
    r = subprocess.run([sys.executable, str(ROOT / 'security' / 'sensitivity' / 'build_catalog_sql.py'), '--check'],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
