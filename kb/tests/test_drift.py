"""AI-015: kb.drift against a KB copy and an invented operation directory (no network)."""
import csv
import io
import json
import shutil

import pytest

from kb import drift, gen_manifest, snapshot

KB = "psa"
REL = drift.KBS[KB]["file"]


def directory_html(drop=()):
    """An operations index listing every PSA SOAP operation, plus invented ones so the page is a plausible size."""
    rows = list(csv.DictReader(io.StringIO((snapshot.kb_dir(KB) / REL).read_text())))
    links = [f'<a href="../{r["service"]}/v99.1/{r["operation"]}.html">x</a><a href="../{r["service"]}/v99.1/{r["service"]}.html">s</a>'
             for r in rows if r["protocol"] == "SOAP" and r["op_id"] not in drop]
    links += [f'<a href="../Invented_Service/v99.1/Invented_Operation_{n}.html">x</a>' for n in range(600)]
    return "<html>" + "".join(links) + "</html>"


@pytest.fixture
def copy(tmp_path):
    d = tmp_path / KB
    shutil.copytree(snapshot.kb_dir(KB), d)
    hl = tmp_path / "SNAPSHOT.json"
    shutil.copy(snapshot.HASH_LIST, hl)
    base = tmp_path / "baseline.csv"
    shutil.copy(snapshot.kb_dir(KB) / REL, base)
    state = tmp_path / "state.json"
    common = dict(kb_dir=d, baseline=base, state_path=state, hash_list_path=hl, config_path=snapshot.config_path(KB),
                  today="2026-01-01")
    # first run records the invented directory's counts, so later runs compare like with like
    drift.run(KB, write=True, directory_html=directory_html(), **common)
    return d, hl, common


def remove_row(d, op_id):
    head, rows = drift.read_csv((d / REL).read_text())
    keep = [r for r in rows if r[0] != op_id]
    assert len(keep) == len(rows) - 1
    (d / REL).write_text(drift.write_csv(head, keep))


def test_no_drift_changes_nothing(copy):
    d, hl, common = copy
    before = {p: (d / p).read_bytes() for p in snapshot.files_on_disk(d)}
    found, calls, md = drift.run(KB, write=True, directory_html=directory_html(), **common)
    assert not found["drift"] and calls == []
    assert md.splitlines()[2].startswith("No drift on 2026-01-01")
    assert before == {p: (d / p).read_bytes() for p in snapshot.files_on_disk(d)}


def test_a_removed_operation_is_restored_exactly_and_names_its_source_call(copy):
    d, hl, common = copy
    original = (d / REL).read_bytes()
    op = "Resource_Management.Get_Project_Notes"
    remove_row(d, op)
    found, _, md = drift.run(KB, write=True, directory_html=directory_html(), **common)
    assert [r["op_id"] for r in found["restore"]] == [op]
    assert "operations/index.html lists Resource_Management/v99.1/Get_Project_Notes.html" in found["restore"][0]["source_call"]
    assert (d / REL).read_bytes() == original            # exactly that row, in its place
    assert op in md and "## Restored rows (1)" in md
    # the KB copy is consistent again: manifest regenerated, hash list entry matches
    assert gen_manifest.generate(snapshot.config_path(KB), d) == json.loads((d / "kb_manifest.json").read_text())
    entry = json.loads(hl.read_text())[KB]
    assert entry["files"][REL]["sha256"] == snapshot.sha256(d / REL)
    assert entry["snapshot_sha256"] == snapshot.tree_sha(d)


def test_an_operation_gone_upstream_is_reported_not_removed(copy):
    d, hl, common = copy
    op = "Resource_Management.Put_Project_Note"
    found, _, md = drift.run(KB, write=True, directory_html=directory_html(drop={op}), **common)
    assert found["gone_upstream"] == [op] and found["drift"]
    assert op in (d / REL).read_text()
    assert json.loads(common["state_path"].read_text())["gone_upstream"] == [op]
    assert "Resource_Management" in found["source_changed"]          # its count fell by one


def test_a_row_missing_everywhere_is_not_restored(copy):
    d, hl, common = copy
    op = "Resource_Management.Put_Resource_Note"
    remove_row(d, op)
    found, _, _ = drift.run(KB, write=False, directory_html=directory_html(drop={op}), **common)
    assert found["restore"] == [] and found["dropped_everywhere"] == [op]


def test_state_holds_no_operation_names():
    state = json.loads((drift.STATE_DIR / f"{KB}.json").read_text())
    assert all(set(v) == {"version", "operations", "names_sha256"} for v in state["services"].values())
    assert "Get_" not in json.dumps(state["services"]) and "Put_" not in json.dumps(state["services"])


def test_reads_only_the_public_directory():
    with pytest.raises(RuntimeError, match="public API directory"):
        drift.fetch("https://example.invalid/x", [])
    assert drift.OPS_URL.startswith(drift.HOST)


def test_a_thin_directory_page_is_refused(copy):
    d, hl, common = copy
    with pytest.raises(SystemExit, match="refusing"):
        drift.run(KB, directory_html="<html></html>", **common)


def _git(repo, *a):
    import subprocess
    cfg = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *cfg, *a], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def test_the_baseline_comes_from_the_recorded_commit_through_git(copy, tmp_path):
    """The scheduled job checks out main, so HEAD always equals the KB: the baseline must be the state's
    baseline_commit. A row removed in a later commit on 'main' is restored, and a written state moves the baseline."""
    d, hl, common = copy
    repo = tmp_path / "repo"
    f = repo / "kb" / "snapshot" / KB / REL
    f.parent.mkdir(parents=True)
    f.write_bytes((d / REL).read_bytes())
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "reviewed")
    reviewed = _git(repo, "rev-parse", "HEAD")
    op = "Resource_Management.Get_Project_Notes"
    remove_row(d, op)
    f.write_bytes((d / REL).read_bytes())
    _git(repo, "commit", "-qam", "row dropped on main")
    common = {**common, "baseline": None, "repo": repo}
    state = json.loads(common["state_path"].read_text())
    state.pop("baseline_commit")
    common["state_path"].write_text(json.dumps(state))
    # HEAD as the baseline (no recorded commit) cannot see the drop
    found, _, _ = drift.run(KB, directory_html=directory_html(), **common)
    assert found["restore"] == []
    # the recorded commit can, and --baseline-ref overrides it the same way
    common["state_path"].write_text(json.dumps({**state, "baseline_commit": reviewed}))
    found, _, md = drift.run(KB, directory_html=directory_html(), **common)
    assert [r["op_id"] for r in found["restore"]] == [op] and "KB master too" in md
    found, _, _ = drift.run(KB, directory_html=directory_html(), baseline_ref=reviewed,
                            **{**common, "state_path": tmp_path / "none.json"})
    assert [r["op_id"] for r in found["restore"]] == [op]
    with pytest.raises(SystemExit, match="commit sha"):
        drift.run(KB, directory_html=directory_html(), baseline_ref="main; rm -rf /", **common)
    # a run that restored rows keeps the reviewed baseline (HEAD lacks the restored row)
    drift.run(KB, write=True, directory_html=directory_html(drop={"Resource_Management.Put_Project_Note"}), **common)
    assert json.loads(common["state_path"].read_text())["baseline_commit"] == reviewed


def test_committed_state_names_a_baseline_commit_holding_the_current_kb():
    state = json.loads((drift.STATE_DIR / f"{KB}.json").read_text())
    # the recorded commit exists and holds the KB file (a PR that edits the KB need not bump it; the next
    # state-writing run on main moves it)
    assert drift.baseline_text(KB, REL, ref=state["baseline_commit"]).startswith((snapshot.kb_dir(KB) / REL).read_text().splitlines()[0])
