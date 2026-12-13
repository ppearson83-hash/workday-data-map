"""IND-016: dry run of an industry solution. Offline: a fake tenant that holds nothing yet."""
import json, os, shutil, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from tb import client as C, dryrun   # noqa: E402

DEMO = "7caff83d6888"


class EmptyTenant:
    """Answers every Get_ with no records; records any write it is asked to send."""

    def __init__(self, apply):
        self.apply, self.sent, self.calls, self.ops = apply, [], {"read": 0, "write": 0}, []

    def soap(self, svc, body):
        kind = C.check_soap(svc, C.envelope(body), self.apply)
        self.calls[kind] += 1
        op = C.root_operation(C.envelope(body))
        self.ops.append(op)
        if kind == "write":
            self.sent.append(body)
        name = op.replace("_Request", "_Response")
        return 200, (f'<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><wd:{name} '
                     f'xmlns:wd="urn:com.workday/bsvc"><wd:Response_Results><wd:Total_Pages>1</wd:Total_Pages>'
                     f'</wd:Response_Results></wd:{name}></env:Body></env:Envelope>').encode()


def load_files(sol):
    return [(c["id"], f) for c in sol["components"] for f in dryrun.files_of(c)]


@pytest.fixture(scope="module")
def saas(tmp_path_factory):
    out = tmp_path_factory.mktemp("dry")
    t = EmptyTenant(apply=True)   # even a client that would let writes through is never asked to send one
    rc = dryrun.run(t, {"command": "dryrun", "tenant": DEMO, "solution": "saas"}, str(out))
    return rc, t, json.load(open(out / "report.json")), (out / "summary.md").read_text()


def test_the_dry_run_only_reads(saas):
    _, t, rep, _ = saas
    assert t.sent == [] and t.calls["write"] == 0 and t.calls["read"] > 0
    assert all(op.startswith("Get_") for op in t.ops)
    # one read per object, shared by the files that load it (three organisation files, one Get_Organizations)
    assert t.ops.count("Get_Organizations") == 1


def test_every_load_file_gets_one_of_three_answers(saas):
    _, _, rep, md = saas
    _, sol = dryrun.solution("saas")
    assert [(f["component"], f["file"]) for f in rep["files"]] == load_files(sol)
    assert {f["result"] for f in rep["files"]} <= {"would_load", "would_fail", "not_supported"}
    for f in rep["files"]:
        assert f.get("reason") if f["result"] == "not_supported" else True
        assert f.get("reasons") if f["result"] == "would_fail" else True
        assert f["file"] in md
    assert sum(rep["totals"].values()) == len(rep["files"])
    assert "Nothing was written to the tenant" in md


def test_files_with_a_ready_step_are_planned_and_the_rest_say_why(saas):
    _, _, rep, _ = saas
    by = {f["file"]: f for f in rep["files"]}
    loc = by["locations.csv"]
    assert loc["result"] == "would_load" and loc["step"] == "foundation.locations"
    assert loc["counts"]["create"] == loc["rows"] > 0
    prof = by["job_profiles.csv"]   # a draft write is planned, not failed; the warning says how an apply sends it
    assert prof["result"] == "would_load" and prof["counts"]["create"] == prof["rows"] > 0
    assert by["job_family_groups.csv"]["step"] == "jobs.job_family_groups"   # an `also` file finds its own step
    assert by["security_groups.csv"]["result"] == "not_supported" and "guided" in by["security_groups.csv"]["reason"]
    assert by["workers.csv"]["result"] == "not_supported" and "eib" in by["workers.csv"]["reason"]
    assert by["account_sets.csv"]["result"] == "not_supported" and "no step" in by["account_sets.csv"]["reason"]
    assert by["customer_contracts.csv"]["result"] == "not_supported"


def test_a_bad_row_is_reported_as_would_fail_with_its_reason(tmp_path, monkeypatch):
    src = os.path.join(dryrun.SOLUTIONS, "saas")
    sols = tmp_path / "solutions"
    shutil.copytree(src, sols / "saas")
    p = sols / "saas" / "locations.csv"
    lines = p.read_text().splitlines()
    cells = lines[1].split(",")
    cells[1] = ""   # Name is required
    lines[1] = ",".join(cells)
    p.write_text("\n".join(lines) + "\n")
    monkeypatch.setattr(dryrun, "SOLUTIONS", str(sols))
    t = EmptyTenant(apply=False)
    rc = dryrun.run(t, {"tenant": DEMO, "solution": "saas", "components": ["locations"]}, str(tmp_path / "o"))
    rep = json.load(open(tmp_path / "o" / "report.json"))
    assert rc == 1 and t.sent == []
    (f,) = rep["files"]
    assert f["result"] == "would_fail" and any("line 2" in r and "Name: required" in r for r in f["reasons"])


def test_solution_and_file_names_cannot_leave_the_solution_folder(tmp_path, monkeypatch):
    for bad in ("../tenantbuild", "saas/..", "", "SAAS", "nosuch"):
        with pytest.raises(dryrun.DryRunError):
            dryrun.solution(bad)
    folder, _ = dryrun.solution("saas")
    for bad in ("../generic/locations.csv", "locations.txt", "/etc/passwd"):
        with pytest.raises(dryrun.DryRunError):
            dryrun.read_file(folder, bad)


def test_handoff_accepts_a_dryrun_and_refuses_one_that_applies(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, ".github", "scripts"))
    try:
        import handoff
    finally:
        sys.path.pop(0)
    handoff._tenantbuild({"command": "dryrun", "tenant": DEMO, "solution": "saas"})
    for bad in ({"command": "dryrun", "tenant": DEMO, "solution": "saas", "apply": True},
                {"command": "dryrun", "tenant": DEMO, "solution": "../x"},
                {"command": "dryrun", "tenant": DEMO}):
        with pytest.raises(ValueError):
            handoff._tenantbuild(bad)


def test_the_draft_warning_shows_in_the_summary(saas):
    _, _, rep, md = saas
    prof = next(f for f in rep["files"] if f["file"] == "job_profiles.csv")
    assert prof["warnings"]
    row = next(l for l in md.splitlines() if "| job_profiles.csv |" in l)
    assert "warning: " in row and "confirm_drafts" in row


def test_not_supported_needs_no_file_on_disk(tmp_path, monkeypatch):
    sols = tmp_path / "solutions"
    shutil.copytree(os.path.join(dryrun.SOLUTIONS, "saas"), sols / "saas")
    os.remove(sols / "saas" / "security_groups.csv")   # guided: decided by the catalogue alone
    monkeypatch.setattr(dryrun, "SOLUTIONS", str(sols))
    comp = next(c["id"] for c in dryrun.solution("saas")[1]["components"] if "security_groups.csv" in dryrun.files_of(c))
    dryrun.run(EmptyTenant(apply=False), {"tenant": DEMO, "solution": "saas", "components": [comp]}, str(tmp_path / "o"))
    rep = json.load(open(tmp_path / "o" / "report.json"))
    f = next(f for f in rep["files"] if f["file"] == "security_groups.csv")
    assert f["result"] == "not_supported"


class RefusingTenant(EmptyTenant):
    def soap(self, svc, body):
        raise RuntimeError("The task submitted is not authorized")


def test_a_failed_tenant_read_is_labelled_environment_not_file(tmp_path):
    rc = dryrun.run(RefusingTenant(apply=False), {"tenant": DEMO, "solution": "saas", "components": ["locations"]}, str(tmp_path / "o"))
    rep = json.load(open(tmp_path / "o" / "report.json"))
    (f,) = rep["files"]
    assert rc == 1 and f["result"] == "would_fail" and f["cause"] == "environment"
    assert f["reasons"][0].startswith(dryrun.ENV_NOTE)
    assert dryrun.ENV_NOTE in (tmp_path / "o" / "summary.md").read_text()


def test_a_bad_row_is_labelled_file(tmp_path, monkeypatch):
    sols = tmp_path / "solutions"
    shutil.copytree(os.path.join(dryrun.SOLUTIONS, "saas"), sols / "saas")
    p = sols / "saas" / "locations.csv"
    lines = p.read_text().splitlines()
    cells = lines[1].split(","); cells[1] = ""; lines[1] = ",".join(cells)
    p.write_text("\n".join(lines) + "\n")
    monkeypatch.setattr(dryrun, "SOLUTIONS", str(sols))
    dryrun.run(EmptyTenant(apply=False), {"tenant": DEMO, "solution": "saas", "components": ["locations"]}, str(tmp_path / "o"))
    (f,) = json.load(open(tmp_path / "o" / "report.json"))["files"]
    assert f["cause"] == "file"


@pytest.mark.parametrize("comps", [["nosuch"], "locations", [], [1], ["locations", "nosuch"]])
def test_unknown_or_malformed_components_are_refused(tmp_path, comps):
    t = EmptyTenant(apply=False)
    with pytest.raises(dryrun.DryRunError):
        dryrun.run(t, {"tenant": DEMO, "solution": "saas", "components": comps}, str(tmp_path / "o"))
    assert t.calls["read"] == 0
