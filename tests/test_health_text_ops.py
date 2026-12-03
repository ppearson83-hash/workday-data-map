"""text_contains / text_not_contains (HC-I-010): a string, an instance's descriptor, or any item of a list holds the
text. Python and JS must agree, including on bad values."""
import importlib.util, json, os, shutil, subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")
spec = importlib.util.spec_from_file_location("health_runner_to", os.path.join(ROOT, "health", "runner.py"))
hr = importlib.util.module_from_spec(spec); spec.loader.exec_module(hr)

ROWS = [{"workdayID": "t1", "f": {"id": "1", "descriptor": "Token for Payroll Internal Client"}},
        {"workdayID": "t2", "f": {"id": "2", "descriptor": "Token for Vendor App"}},
        {"workdayID": "t3", "f": "Vendor Internal Client"},
        {"workdayID": "t4", "f": [{"descriptor": "a"}, {"descriptor": "b Internal Client"}]},
        {"workdayID": "t5", "f": None}, {"workdayID": "t6", "f": []}, {"workdayID": "t7", "f": {"id": "7"}},
        {"workdayID": "t11", "f": "x\U0001F600"}, {"workdayID": "t8", "f": True}, {"workdayID": "t9", "f": 12}, {"workdayID": "t10", "f": {"descriptor": 5}}]


def pack(op, value):
    return {"pack": "t", "checks": [{"id": "HC-X-001", "population": {"tool": "q", "args": {}},
                                     "fail_when": {"field": "f", "op": op, "value": value},
                                     "metric": "count", "green_max": 0, "amber_max": 100, "evidence_field": "workdayID"}]}


CASES = [("text_contains", "\ud83d"), ("text_not_contains", "\ud83d"), ("text_contains", "\U0001F600"), ("text_contains", "Internal Client"), ("text_not_contains", "Internal Client"), ("text_contains", "1"),
         ("text_contains", ""), ("text_contains", None), ("text_contains", ["x"]), ("text_not_contains", 3)]
FX = {"as_of": "2026-12-01", "responses": [{"tool": "q", "match": "", "total": len(ROWS), "rows": ROWS}]}


def test_python_counts():
    run = lambda op, v: hr.run_pack(pack(op, v), hr.fixture_call(FX), "2026-12-01")["results"][0]
    assert run("text_contains", "Internal Client")["failing"] == 3          # t1, t3, t4
    assert run("text_not_contains", "Internal Client")["failing"] == 2      # t2 and t11: a field with no text matches neither
    assert run("text_contains", "")["status"] == "error"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("op,value", CASES)
def test_js_agrees(tmp_path, op, value):
    p, f = tmp_path / "p.json", tmp_path / "f.json"
    p.write_text(json.dumps(pack(op, value))); f.write_text(json.dumps(FX))
    out = subprocess.run([NODE, "health/runner.mjs", str(p), str(f)], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == hr.run_pack(pack(op, value), hr.fixture_call(FX), "2026-12-01")
