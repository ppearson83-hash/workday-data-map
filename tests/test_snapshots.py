"""ASM-005 private snapshot store: outside the repo, private permissions, retention and delete, frozen snapshots
verified on read, and the public scan rejects a snapshot copied into public/."""
import json, os, pathlib, stat, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "snapshots"))
import store  # noqa: E402


@pytest.fixture
def r(tmp_path, monkeypatch):
    monkeypatch.setenv("WDMAP_TODAY", "2026-12-02")
    return store.root(str(tmp_path / "private"))


def files(tmp_path):
    a = tmp_path / "frozen_workers.csv"
    a.write_text("id,gender,base_pay\n" + "".join(f"W{i},F,{50000 + i}\n" for i in range(10)))
    b = tmp_path / "readiness.json"
    b.write_text('{"workers": 1}\n')
    return [a, b]


def test_root_must_be_outside_repo_and_public(tmp_path):
    for bad in (ROOT, ROOT / "assessment" / "private", tmp_path / "site" / "public" / "x"):
        with pytest.raises(store.StoreError):
            store.root(str(bad))
    g = tmp_path / "gitrepo"
    g.mkdir()
    subprocess.run(["git", "init", "-q", str(g)], check=True)
    with pytest.raises(store.StoreError, match="git work tree"):
        store.root(str(g / "snaps"))
    with pytest.raises(store.StoreError, match="WDMAP_SNAPSHOT_DIR"):
        os.environ.pop("WDMAP_SNAPSHOT_DIR", None)
        store.root(None)


def test_put_is_private_and_verifies(r, tmp_path):
    m = store.put(r, "Demo pay 2026", files(tmp_path), days=30)
    d = r / m["id"]
    assert m["id"] == "2026-12-02-demo-pay-2026" and m["expires"] == "2027-01-01" and m["marker"] == store.MARKER
    assert stat.S_IMODE(os.stat(r).st_mode) == 0o700 and stat.S_IMODE(os.stat(d).st_mode) == 0o700
    assert all(stat.S_IMODE(os.stat(p).st_mode) == 0o600 for p in d.iterdir())
    assert store.verify(r, m["id"]) == []
    assert store.read(r, m["id"], "frozen_workers.csv").startswith(b"id,gender")


def test_frozen_snapshot_detects_tampering(r, tmp_path):
    m = store.put(r, "filed", files(tmp_path), freeze_now=True)
    assert m["frozen"]["manifest_sha256"]
    p = r / m["id"] / "frozen_workers.csv"
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o400
    os.chmod(p, 0o600)
    p.write_text("id,gender,base_pay\nW1,F,99999\n")
    assert store.verify(r, m["id"]) == ["frozen_workers.csv has changed since it was stored"]
    with pytest.raises(store.StoreError, match="failed verification"):
        store.read(r, m["id"], "readiness.json")  # any read of a tampered frozen snapshot is refused
    (r / m["id"] / "extra.csv").write_text("x")
    assert any("added" in x for x in store.verify(r, m["id"]))


def test_retention_and_delete(r, tmp_path, monkeypatch):
    short = store.put(r, "short", files(tmp_path), days=10)
    frozen = store.put(r, "filed", files(tmp_path), days=400, freeze_now=True)
    with pytest.raises(store.StoreError, match="frozen until"):
        store.delete(r, frozen["id"])
    assert store.purge(r) == []
    monkeypatch.setenv("WDMAP_TODAY", "2026-12-12")
    assert store.purge(r, dry_run=True) == [short["id"]] and (r / short["id"]).exists()
    assert store.purge(r) == [short["id"]] and not (r / short["id"]).exists()
    assert store.delete(r, frozen["id"], force=True) == frozen["id"] and not (r / frozen["id"]).exists()
    with pytest.raises(store.StoreError):
        store.load(r, "../etc")


def test_cli(r, tmp_path):
    env = {**os.environ, "WDMAP_SNAPSHOT_DIR": str(r), "WDMAP_TODAY": "2026-12-02"}
    run = lambda *a: subprocess.run([sys.executable, str(ROOT / "assessment/snapshots/store.py"), *a],
                                    capture_output=True, text=True, env=env)
    out = run("put", "cli", *map(str, files(tmp_path)), "--freeze").stdout.split("\n")
    sid, h = out[0], out[1].split()[1]
    assert run("verify", sid, "--expect", h).returncode == 0 and run("verify", sid, "--expect", "0" * 64).returncode == 1
    assert "frozen" in run("list").stdout and run("verify", sid).stdout.strip() == "intact"
    assert run("delete", sid).returncode == 2 and run("delete", sid, "--force").returncode == 0


def test_public_build_fails_on_a_snapshot(r, tmp_path):
    m = store.put(r, "leak", files(tmp_path))
    pub = tmp_path / "public"
    pub.mkdir()
    (pub / "data.json").write_text((r / m["id"] / "snapshot.json").read_text())  # renamed manifest: marker
    renamed = tmp_path / "public2"
    renamed.mkdir()
    (renamed / "table.txt").write_bytes((r / m["id"] / "frozen_workers.csv").read_bytes())  # renamed data file
    scan = [sys.executable, str(ROOT / "pipeline/scan_public.py")]
    out = subprocess.run(scan + [str(pub)], capture_output=True, text=True)
    assert out.returncode == 1 and "snapshot_marker" in out.stderr
    env = {**os.environ, "WDMAP_SNAPSHOT_DIR": str(r)}
    out = subprocess.run(scan + [str(renamed)], capture_output=True, text=True, env=env)
    assert out.returncode == 1 and "snapshot_file" in out.stderr
    clean = tmp_path / "public3"
    clean.mkdir()
    (clean / "ok.txt").write_text("catalog metadata only\n")
    assert subprocess.run(scan + [str(clean)], capture_output=True, text=True, env=env).returncode == 0


def test_rewritten_manifest_caught_by_expected_hash(r, tmp_path):
    m = store.put(r, "filed", files(tmp_path), freeze_now=True)
    kept = m["frozen"]["manifest_sha256"]  # held with the filing, outside the store
    d = r / m["id"]
    p = d / "frozen_workers.csv"
    os.chmod(p, 0o600)
    p.write_text("id,gender,base_pay\nW1,F,1\n")
    meta = json.loads((d / "snapshot.json").read_text())
    meta["files"]["frozen_workers.csv"] = store._sha(p)
    meta["frozen"]["manifest_sha256"] = store._manifest_hash(meta)
    (d / "snapshot.json").write_text(json.dumps(meta))
    assert store.verify(r, m["id"]) == []  # a full rewrite fools the local check...
    assert store.verify(r, m["id"], expect=kept)  # ...but not the hash kept with the filing
    with pytest.raises(store.StoreError):
        store.read(r, m["id"], "frozen_workers.csv", expect=kept)


def test_bad_names_orphans_and_tiny_files(r, tmp_path):
    bad = tmp_path / "snapshot.json"
    bad.write_text("{}")
    with pytest.raises(store.StoreError, match="reserved"):
        store.put(r, "x", [bad])
    assert store.orphans(r) == []
    (r / ".tmp-2026-12-02-x-1").mkdir()
    assert store.purge(r) == [".tmp-2026-12-02-x-1"]
    m = store.put(r, "y", files(tmp_path))
    meta = json.loads((r / m["id"] / "snapshot.json").read_text())
    meta["files"]["../../escape"] = "0" * 64
    (r / m["id"] / "snapshot.json").write_text(json.dumps(meta))
    with pytest.raises(store.StoreError, match="bad file name"):
        store.verify(r, m["id"])
    empty = tmp_path / "empty.txt"
    empty.write_text("")
    store.put(r, "z", [empty])
    pub = tmp_path / "pub"
    pub.mkdir()
    (pub / "blank.txt").write_text("")
    env = {**os.environ, "WDMAP_SNAPSHOT_DIR": str(r)}
    assert subprocess.run([sys.executable, str(ROOT / "pipeline/scan_public.py"), str(pub)],
                          capture_output=True, text=True, env=env).returncode == 0
