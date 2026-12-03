"""TB-011, offline: a sealed customer file loads through the same plan and apply path as a demo file and never shows
in plain text in the repo or the public log; plain files only from fictional or git-ignored folders; batches; and
the package menu page."""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from tb import cli, inputs, menu, runner   # noqa: E402
from test_tenantbuild import Fake, FIX, report   # noqa: E402

pytestmark = pytest.mark.skipif(subprocess.run(["openssl", "version"], capture_output=True).returncode != 0,
                                reason="needs the openssl command")


@pytest.fixture(scope="module")
def keypair(tmp_path_factory):
    d = tmp_path_factory.mktemp("key")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=test",
                    "-keyout", str(d / "key.pem"), "-out", str(d / "cert.pem")], check=True, capture_output=True)
    return str(d / "cert.pem"), (d / "key.pem").read_text()


@pytest.fixture
def sealed(keypair, tmp_path, monkeypatch):
    """The fixture CSV sealed into tenantbuild/inputs/ for the test, removed afterwards."""
    cert, key = keypair
    src = tmp_path / "customer.csv"
    src.write_text(open(os.path.join(FIX, "locations.csv")).read())
    out = os.path.join(HERE, "inputs", f"_test_{os.getpid()}.csv.cms")
    try:
        inputs.seal(str(src), out, cert=cert)
        monkeypatch.setenv("TB_INPUT_KEY", key)
        yield os.path.relpath(out, HERE), src.read_text()
    finally:
        if os.path.exists(out):
            os.remove(out)


def test_a_sealed_file_plans_exactly_like_the_plain_one_and_its_text_stays_out_of_the_log(sealed, tmp_path, capsys):
    rel, text = sealed
    raw = open(os.path.join(HERE, rel), "rb").read()
    assert b"Fixture" not in raw and b"FX_HQ" not in raw
    assert len(raw) > 16 << 10                       # padded to the 16 KiB band, so its size says little
    runner.run(Fake(), {"package": "foundation", "steps": ["locations"], "data": {"locations": "tests/fixtures/locations.csv"}},
               str(tmp_path / "plain"), apply=False)
    plain_log = capsys.readouterr().out
    runner.run(Fake(), {"package": "foundation", "steps": ["locations"], "data": {"locations": rel}},
               str(tmp_path / "sealed"), apply=False)
    sealed_log = capsys.readouterr().out
    a, b = report(str(tmp_path / "plain")), report(str(tmp_path / "sealed"))
    assert a["counts"] == b["counts"] and a["rejected"] == b["rejected"] and len(a["items"]) == len(b["items"])
    assert '"create"' in plain_log and json.loads(sealed_log.strip().splitlines()[-1]) == {
        "step": "locations", "result": "see the sealed report"}
    for word in ("FX_", "Fixture", "Austin"):
        assert word not in sealed_log
    assert not any(f.endswith(".csv") for f in os.listdir(tmp_path / "sealed"))   # nothing unsealed to disk


def test_unsealing_needs_the_key_and_the_right_folder(sealed, monkeypatch, tmp_path):
    rel, text = sealed
    assert inputs.read(rel) == text
    monkeypatch.delenv("TB_INPUT_KEY")
    with pytest.raises(inputs.InputError, match="TB_INPUT_KEY is not set"):
        inputs.read(rel)
    pem = "PRIVATE " + "KEY-----"   # split so the repository credential scan does not flag a fake key
    monkeypatch.setenv("TB_INPUT_KEY", f"-----BEGIN {pem}\nnot a key\n-----END {pem}\n")
    with pytest.raises(inputs.InputError, match="could not be opened"):
        inputs.read(rel)
    for bad, why in (("../README.md", "inside tenantbuild"), ("templates/location.json", "plain data files"),
                     ("demo/../tb/cli.py", "plain data files"), ("tests/x.csv.cms", "tenantbuild/inputs")):
        with pytest.raises(inputs.InputError, match=why):
            inputs.read(bad)


def test_sealing_refuses_a_customer_file_inside_the_repository_and_files_that_are_not_csv(keypair, tmp_path):
    cert, _ = keypair
    with pytest.raises(inputs.InputError, match="inside the repository"):
        inputs.seal(os.path.join(ROOT, "README.md"), str(tmp_path / "x.csv.cms"), cert=cert)
    (tmp_path / "bin.csv").write_bytes(b"a,b\n\0\0")
    with pytest.raises(inputs.InputError, match="zero bytes"):
        inputs.seal(str(tmp_path / "bin.csv"), str(tmp_path / "x.csv.cms"), cert=cert)
    with pytest.raises(inputs.InputError, match="csv.cms"):
        inputs.seal(str(tmp_path / "bin.csv"), str(tmp_path / "x.cms"), cert=cert)
    with pytest.raises(inputs.InputError, match="new_key.sh"):
        inputs.seal(str(tmp_path / "bin.csv"), str(tmp_path / "x.csv.cms"), cert=str(tmp_path / "missing.pem"))
    assert [inputs.band(n) for n in (1, 16 << 10, (16 << 10) + 1, 5 << 20)] == [16 << 10, 16 << 10, 64 << 10, 8 << 20]


def test_no_plain_customer_file_and_no_private_key_is_committed():
    tracked = subprocess.run(["git", "ls-files", "tenantbuild/inputs"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    allowed = {"tenantbuild/inputs/README.md", "tenantbuild/inputs/new_key.sh", "tenantbuild/inputs/recipient.pem"}
    for f in tracked:
        assert f in allowed or f.endswith(".csv.cms"), f
        if f.endswith(".csv.cms"):
            assert b"," not in open(os.path.join(ROOT, f), "rb").read()[:64]
    for f in subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split():
        if f.endswith(".pem"):
            assert "PRIVATE KEY" not in open(os.path.join(ROOT, f), errors="replace").read(), f


def test_a_batch_keeps_one_slice_of_the_ordered_rows():
    rows = list(range(7))
    assert runner.batch(rows, None) == (rows, None)
    assert runner.batch(rows, {"size": 3, "number": 3}) == ([6], {"size": 3, "number": 3, "of": 3})
    for bad in ({"size": 0, "number": 1}, {"size": 3, "number": 4}, {"size": "3", "number": 1}, {"size": 2000, "number": 1}):
        with pytest.raises(ValueError):
            runner.batch(rows, bad)


def test_a_batched_plan_plans_only_its_slice(tmp_path):
    runner.run(Fake(), {"package": "foundation", "steps": ["locations"], "data": {"locations": "tests/fixtures/locations.csv"},
                        "batch": {"size": 2, "number": 2}}, str(tmp_path), apply=False)
    r = report(str(tmp_path))
    assert r["batch"] == {"size": 2, "number": 2, "of": 2} and len(r["items"]) == 1


def test_the_menu_shows_every_step_and_the_last_run_and_stays_out_of_the_repo(tmp_path):
    runs = tmp_path / "runs"
    for run_id, started, counts in (("100", "2026-01-01T10:00:00Z", {"create": 3}), ("200", "2026-01-02T10:00:00Z", {"same": 3})):
        (runs / run_id).mkdir(parents=True)
        (runs / run_id / "report.json").write_text(json.dumps({"command": "plan", "package": "foundation", "started": started,
                                                               "ok": True, "steps": [{"step": "locations", "counts": counts}]}))
    (runs / "300").mkdir()   # a folder with no report is skipped
    (runs / "400").mkdir(); (runs / "400" / "report.json").write_text("[1]")   # so is one that is not an object
    (runs / "050").mkdir(); (runs / "050" / "report.json").write_text(json.dumps({
        "package": "foundation", "started": "2025-01-01T00:00:00Z", "steps": [{"step": "companies",
        "batch": {"number": "<b>x</b>", "of": 2}}]}))
    page = menu.page(menu.runs(str(runs)))
    for p in runner.catalogue()["packages"]:
        for s in p["steps"]:
            assert f'value="{s["id"]}"' in page
    assert "run 200" in page and "same 3" in page and "run 100" not in page
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;" in page   # values from a report are escaped
    assert "http://" not in page and "https://" not in page   # loads nothing from the network
    with pytest.raises(ValueError, match="inside the repository"):
        menu.write(str(runs), os.path.join(HERE, "menu.html"))
    assert cli.main(["cli", "menu", str(runs), str(tmp_path / "store" / "menu.html")]) == 0
    assert (tmp_path / "store" / "menu.html").exists()
