"""The pinned knowledge base snapshot (MAP-011). Run: python -m pytest kb/tests"""
import gzip
import json
import re
import shutil
import subprocess
import sys

import pytest

from kb import gen_manifest, refresh, snapshot, validate
from kb.keys import REPO

MASTERS_MOUNTED = all(p.is_dir() for p in snapshot.MASTERS.values())


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_snapshot_matches_its_manifest(kb):
    assert snapshot.problems(kb) == []


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_manifest_is_regenerated_from_the_snapshot(kb):
    """kb_manifest.json is exactly what gen_manifest makes from the snapshot and its config."""
    assert gen_manifest.generate(snapshot.config_path(kb), snapshot.kb_dir(kb)) == snapshot.manifest(kb)


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_hash_list_matches_snapshot(kb):
    entry = snapshot.hash_list()[kb]
    d = snapshot.kb_dir(kb)
    assert {p: e["sha256"] for p, e in entry["files"].items()} == {
        p: snapshot.sha256(d / p) for p in snapshot.files_on_disk(d) if p != "kb_manifest.json"}
    assert entry["snapshot_sha256"] == snapshot.snapshot_sha(kb)
    assert entry["manifest_sha256"] == snapshot.sha256(snapshot.manifest_path(kb))


def test_snapshot_has_one_folder_per_kb_and_nothing_else():
    dirs = sorted(p.name for p in snapshot.ROOT.iterdir() if p.is_dir() and p.name != "__pycache__")
    assert dirs == sorted(snapshot.KBS)
    assert sorted(snapshot.hash_list()) == sorted(snapshot.KBS)


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_no_tenant_files_in_snapshot(kb):
    files = snapshot.files_on_disk(snapshot.kb_dir(kb))
    assert [p for p in files if snapshot.excluded(p, kb)] == []
    assert not any("tenant" in p.lower() for p in files)


def tenant_keys(obj):
    if isinstance(obj, dict):
        return {k for k in obj if str(k).startswith("tenant_")} | set().union(*(tenant_keys(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(*(tenant_keys(v) for v in obj)) if obj else set()
    return set()


def tenant_sources(obj):
    """Keys named source or *_source whose value is tenant, at any depth."""
    if isinstance(obj, dict):
        hit = {k for k, v in obj.items() if (k == "source" or str(k).endswith("_source")) and str(v).startswith("tenant")}
        return hit | set().union(*(tenant_sources(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(*(tenant_sources(v) for v in obj)) if obj else set()
    return set()


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_no_tenant_values_in_snapshot(kb):
    d = snapshot.kb_dir(kb)
    for p in snapshot.files_on_disk(d):
        text = (d / p).read_text(errors="replace")
        if p.endswith(".csv"):
            header = text.split("\n", 1)[0].split(",")
            assert not [c for c in header if c.startswith(snapshot.REDACT_COLUMN_PREFIXES)], p
            assert not set(header) & set(snapshot.REDACT_COLUMNS.get((kb, p), ())), p
        for pat, _ in snapshot.REDACT_TEXT:
            assert not re.search(pat, text), p
        if p.endswith(".json"):
            assert tenant_keys(json.loads(text)) == set(), p
        rule = snapshot.REDACT_ROWS.get(kb)
        if rule and p.endswith(".csv"):
            import csv as _csv
            with open(d / p, newline="") as f:
                assert not [r for r in _csv.DictReader(f) if r.get(rule[0]) == rule[1]], p
        if p.endswith(".csv"):
            import csv as _csv
            with open(d / p, newline="") as f:
                for r in _csv.DictReader(f):
                    if (r.get("source") or "").startswith("tenant"):
                        assert not [c for c in snapshot.GROUP_COLUMNS if r.get(c)], (p, r.get("bp_id"))
                    for v in r.values():
                        if isinstance(v, str) and v.startswith("{") and "tenant" in v:
                            try:
                                obj = json.loads(v)
                            except ValueError:
                                continue
                            assert tenant_keys(obj) == set(), p
                            assert tenant_sources(obj) == set(), (p, v[:80])


def test_redaction_drops_tenant_columns_and_names():
    raw = b'a,tenant_x,b\n1,"secret, group",2\n'
    out, removed = refresh.redact("x.csv", raw)
    assert out == b"a,b\n1,2\n" and removed == ["column tenant_x"]
    out, removed = refresh.redact("x.csv", b'id,source,attributes\n1,tenant,{}\n2,docs,"{""a"": 1, ""tenant_n"": 5}"\n', "hr")
    assert out == b'id,source,attributes\n2,docs,"{""a"": 1}"\n'
    assert removed == ["1 rows with source=tenant", "key tenant_n in JSON cells"]
    out, removed = refresh.redact("x.json", b'{"a": {"tenant_rows": 3, "b": 1}}')
    assert json.loads(out) == {"a": {"b": 1}} and removed == ["key tenant_rows"]
    out, removed = refresh.redact("x.md", b"reports in the demo tenant abc/def_ghi; more")
    assert out == b"reports in the demo tenant (name not copied); more" and removed


@pytest.mark.skipif(not MASTERS_MOUNTED, reason="KB masters not mounted (CI); kb.refresh --check covers this locally")
@pytest.mark.parametrize("kb", snapshot.KBS)
def test_hash_list_equals_masters(kb):
    """The committed hash list equals the masters. Fails when a master has moved on: run kb.refresh."""
    assert refresh.check_hash_list(kb) == []


def test_path_refuses_files_outside_the_manifest():
    with pytest.raises(FileNotFoundError):
        snapshot.path("hr", "source/catalog_columns.csv")
    with pytest.raises(KeyError):
        snapshot.path("hr-kb", "README.md")
    assert snapshot.path("psa", "psa_chain.csv").is_file()


def test_edited_snapshot_file_fails_integrity(tmp_path):
    """A pull request that changes a snapshot file without regenerating its manifest fails CI."""
    d = tmp_path / "psa"
    shutil.copytree(snapshot.kb_dir("psa"), d)
    p = d / "security" / "security_groups.csv"
    p.write_text(p.read_text() + "x\n")
    assert validate.main([str(d), "--fail-on", "integrity"]) == 1
    (d / "extra.csv").write_text("a\n1\n")
    p.write_text(p.read_text()[:-2])
    assert validate.main([str(d), "--fail-on", "integrity"]) == 1


@pytest.mark.parametrize("kb", snapshot.KBS)
def test_snapshot_passes_integrity(kb):
    assert validate.main([kb, "--fail-on", "integrity"]) == 0


# Only kb/snapshot.py may name where the knowledge bases live.
PATH_REF = re.compile("source/" + "kb|project" + "-files")  # split so this file does not match itself


def test_only_the_loader_names_kb_locations():
    hits = []
    for top in ("pipeline", "mcp", "kb"):
        for p in sorted((REPO / top).rglob("*")):
            rel = p.relative_to(REPO).as_posix()
            if (not p.is_file() or rel == "kb/snapshot.py" or rel.startswith("kb/snapshot/")
                    or "__pycache__" in rel or p.suffix in (".gz", ".parquet", ".arrow", ".xlsx", ".pyc")):
                continue
            for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                if PATH_REF.search(line):
                    hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert hits == []


def test_manifest_and_bundle_record_the_same_snapshot_hashes():
    hashes = snapshot.hashes()
    dm = json.load(open(REPO / "data" / "manifest.json"))["knowledge_bases"]
    assert {k: v["sha256"] for k, v in dm.items()} == hashes
    with gzip.open(REPO / "mcp" / "data" / "map.json.gz") as f:
        assert json.load(f)["meta"]["kb_snapshots"] == hashes


def test_pipeline_does_not_read_the_masters(tmp_path):
    """processes.py and chain.py run from the snapshot alone: point the masters somewhere empty and rebuild into a temp dir."""
    out = tmp_path / "data"
    out.mkdir()
    shutil.copy(REPO / "data" / "tables.parquet", out)
    code = ("import sys, runpy; from pathlib import Path; from kb import snapshot; "
            "snapshot.MASTERS = {k: Path('/nonexistent') for k in snapshot.MASTERS}; "
            f"sys.argv = ['processes.py', {str(out)!r}]; runpy.run_path('pipeline/processes.py', run_name='__main__')")
    subprocess.run([sys.executable, "-c", code], cwd=REPO, check=True, capture_output=True)
    # MAP-007: pipeline/chain.py then rewrites the process link files as views of data/chain.parquet
    subprocess.run([sys.executable, "pipeline/chain.py", str(out)], cwd=REPO, check=True, capture_output=True)
    for n in ("processes", "process_tables", "process_apis", "security_groups", "process_steps", "chain"):
        assert (out / f"{n}.parquet").read_bytes() == (REPO / "data" / f"{n}.parquet").read_bytes()
