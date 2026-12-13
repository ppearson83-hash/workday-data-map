"""TH-008: the full HR compliance pack on the synthetic connector pull and an invented frozen dataset."""
import csv, hashlib, io, json, pathlib, re, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
sys.path.insert(0, str(ROOT / "backlog" / "health"))
import extract  # noqa: E402
import people_compliance as pc  # noqa: E402
import synthetic_pull  # noqa: E402

SALT = "inv-salt-for-tests-only-0123456789abcdef"
POLICIES = {"dsr_policy_version": "inv-dsr-v3", "retention_policy_version": "inv-ret-v2"}


def make_store(tmp, extra=POLICIES):
    out = tmp / "pull"
    reads = synthetic_pull.write(str(out))
    store = tmp / "store"
    extract.to_store(str(out / "extract"), reads, str(store), "2026-12-01T06:00:00Z")
    (store / "tenant_settings.json").write_text(json.dumps({"settings": dict(synthetic_pull.SLICE_SETTINGS, **extra)}))
    return str(store)


def frozen(tmp, rows, tamper=False):
    d = tmp / "frozen"
    d.mkdir(exist_ok=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["id", "gender", "job_profile", "grade", "location", "base_pay"])
    w.writeheader()
    w.writerows(rows)
    blob = buf.getvalue().encode()
    (d / "frozen_workers.csv").write_bytes(blob + (b"x" if tamper else b""))
    (d / "manifest.json").write_text(json.dumps({"file": "frozen_workers.csv", "content_sha256": hashlib.sha256(blob).hexdigest(),
                                                 "reporting_year": 2031}))
    return str(d)


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("hr")
    store = make_store(tmp)
    rows = [{"id": f"inv-w{i:03d}", "gender": "inv-g", "job_profile": "inv-jp", "grade": "inv-gr", "location": "Ruritania", "base_pay": "100"}
            for i in range(20)]
    rows[3]["grade"] = ""
    rows[7]["location"] = ""
    return store, pc.run(store, synthetic_pull.AS_OF, "syn-full", salt=SALT, full=True, frozen=frozen(tmp, rows))


def test_the_full_pack_runs_every_hr_compliance_check(full_run):
    _, doc = full_run
    assert set(doc["checks"]) == set(pc.SLICE) | set(pc.PACK)
    got = {c: r["status"] for c, r in doc["checks"].items()}
    assert got["HC-D-019"] == "amber" and doc["checks"]["HC-D-019"]["by_group"] == {"United Kingdom": 1}  # pack threshold
    assert got["HC-D-023"] == "red" and doc["checks"]["HC-D-023"]["by_group"] == {"United Kingdom": 2}
    assert got["HC-C-020"] == "skipped" and "SOAP" in doc["checks"]["HC-C-020"]["detail"]
    assert got["HC-D-021"] == "skipped"  # no event source named in the tenant settings
    assert doc["line"] == "people compliance: assessed"  # the slice still decides the line


def test_retention_and_dsr_results_name_the_policy_version(full_run, tmp_path):
    _, doc = full_run
    assert doc["checks"]["HC-D-016"]["policy_version"] == "inv-dsr-v3"
    assert doc["checks"]["HC-D-017"]["policy_version"] == "inv-ret-v2"
    bare = pc.run(make_store(tmp_path, extra={}), synthetic_pull.AS_OF, "syn-bare", salt=SALT, full=True)
    assert bare["checks"]["HC-D-016"] == {"status": "skipped", "detail": "needs tenant setting dsr_policy_version"}
    assert bare["checks"]["HC-D-017"]["status"] == "skipped"


def test_pay_transparency_reads_the_frozen_dataset_for_emptiness_only(full_run, tmp_path):
    _, doc = full_run
    r = doc["checks"]["HC-D-018"]
    assert r["failing"] == 2 and r["population"] == 20 and r["status"] == "red"  # 10% empty
    assert r["by_group"] == {pc.NOT_GROUPED: 1, "Ruritania": 1}
    assert r["missing_by_attribute"] == {"grade": 1, "location": 1}
    assert re.fullmatch(r"[0-9a-f]{64}", r["frozen_snapshot"]) and r["reporting_year"] == 2031
    assert "100" not in json.dumps({k: v for k, v in r.items() if k not in ("frozen_snapshot", "evidence_sha256")})
    bad = pc.frozen_check(frozen(tmp_path, [{"id": "inv-w1", "gender": "", "job_profile": "", "grade": "", "location": "", "base_pay": ""}],
                                 tamper=True))
    assert bad == {"status": "error", "detail": "FrozenDatasetChanged"}


def test_no_worker_id_leaves_the_restricted_level(full_run):
    _, doc = full_run
    text = json.dumps(doc)
    assert "inv-w0" not in text and not re.search(r"\b(?:emp|term|dsr)-\d{3}\b", text)
    cat = pc.catalogue()
    for cid, r in doc["checks"].items():
        if r.get("failing") and cat[cid]["output_level"] == "restricted":
            assert r["case"]["level"] == "restricted" and r["evidence_count"] == r["failing"]
        elif r.get("failing"):
            assert "case" not in r and "evidence_count" not in r


def test_the_pack_refuses_to_run_when_switched_off(tmp_path, monkeypatch):
    cfg = tmp_path / "hr.json"
    cfg.write_text(json.dumps({"enabled": False, "gates": []}))
    monkeypatch.setattr(pc, "CONFIG", str(cfg))
    with pytest.raises(pc.PackDisabled):
        pc.run(make_store(tmp_path), synthetic_pull.AS_OF, "off", salt=SALT, full=True)
    assert pc.run(make_store(tmp_path / "b"), synthetic_pull.AS_OF, "slice", salt=SALT)["line"] == "people compliance: assessed"


def test_enabled_only_while_the_privacy_gates_pass():
    cfg = pc.config()
    assert {g["row"] for g in cfg["gates"]} == {"ASM-003", "ASM-019"}
    if not cfg["enabled"]:
        return
    tests = [t for g in cfg["gates"] for t in g["tests"]]
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, "the HR compliance pack is enabled but a privacy gate fails:\n" + r.stdout[-2000:]
