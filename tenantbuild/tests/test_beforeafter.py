"""TB-010: before and after a package. No network, synthetic fixtures only."""
import json, os, re, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
from tb import beforeafter as BA, runner   # noqa: E402
from test_tenantbuild import Fake, GET, req   # noqa: E402

NEW = ('<wd:Location><wd:Location_Reference><wd:ID wd:type="Location_ID">FX_NEW</wd:ID></wd:Location_Reference>'
       '<wd:Location_Data><wd:Location_ID>FX_NEW</wd:Location_ID><wd:Location_Name>Fixture New</wd:Location_Name>'
       '</wd:Location_Data></wd:Location>')


class Tenant(Fake):
    """A fake whose full reads show FX_NEW once it has been written, so the after capture differs from the before."""

    def soap(self, svc, body):
        status, out = super().soap(svc, body)
        if self.sent and "Request_References" not in body and b"Put_Location_Response" not in out:
            out = out.replace(b"</wd:Response_Data>", NEW.encode() + b"</wd:Response_Data>", 1)
        return status, out


def back(body):
    key = re.search(r'Location_ID">([^<]+)<', body).group(1)
    return GET.decode().replace("FX_SAME", key).encode()


def test_an_apply_captures_before_and_after_and_reports_counts_only(tmp_path, capsys):
    assert b"</wd:Response_Data>" in GET
    runner.run(Tenant(apply=True, readback=back), req(), str(tmp_path), apply=True)
    for f in ("capture_before.json", "capture_after.json", "before_after.json"):
        assert (tmp_path / f).exists(), f
    before = json.load(open(tmp_path / "capture_before.json"))["location"]
    after = json.load(open(tmp_path / "capture_after.json"))["location"]
    assert "FX_NEW" not in before and "FX_NEW" in after
    doc = json.load(open(tmp_path / "before_after.json"))
    loc = doc["objects"]["location"]
    assert loc["added"] == ["FX_NEW"] and loc["after"] == loc["before"] + 1 and doc["clean"]
    assert set(doc["kinds"]) == {"added", "changed", "outside", "removed"}
    assert all(k["why_it_matters"] and k["next_step"] for k in doc["kinds"].values())
    rep = json.load(open(tmp_path / "report.json"))["before_after"]
    assert rep["objects"]["location"]["added"] == 1 and rep["file"] == "before_after.json"
    # The public job log never gets a key or a record from the comparison.
    out = capsys.readouterr().out
    assert "before_after" not in out and "Fixture New" not in out


def test_a_plan_reads_nothing_extra_and_writes_no_capture(tmp_path):
    f, g = Fake(), Fake()
    runner.run(f, req(), str(tmp_path / "a"), apply=False)
    assert not (tmp_path / "a" / "capture_before.json").exists()
    assert "before_after" not in json.load(open(tmp_path / "a" / "report.json"))
    runner.run(g, req(), str(tmp_path / "b"), apply=False)
    assert f.calls == g.calls


def test_a_capture_failure_is_recorded_and_changes_nothing_else(tmp_path, monkeypatch):
    plain = runner.run(Fake(apply=True, readback=back), req(), str(tmp_path / "ok"), apply=True)

    def boom(*a, **k):
        raise RuntimeError("read failed")
    monkeypatch.setattr(BA, "capture", boom)
    f = Fake(apply=True, readback=back)
    rc = runner.run(f, req(), str(tmp_path / "x"), apply=True)
    assert rc == plain and len(f.sent) == 1
    assert "read failed" in json.load(open(tmp_path / "x" / "report.json"))["before_after"]["error"]


def test_diff_sorts_each_record_into_what_happened():
    before = {"job_profile": {"A": {"t": "a"}, "B": {"t": "b"}, "C": {"t": "c"}, "D": {"t": "d"}}}
    after = {"job_profile": {"A": {"t": "a"}, "B": {"t": "b2"}, "C": {"t": "c2"}, "E": {"t": "e"}, "F": {"t": "f"}}}
    d = BA.diff(before, after, {"job_profile": {"B", "E"}})["job_profile"]
    assert d["before"] == 4 and d["after"] == 5 and d["unchanged"] == 1
    assert d["added"] == ["E"] and d["changed"] == [{"key": "B", "fields": ["t"]}]
    assert d["outside"] == ["C", "F"] and d["removed"] == ["D"]
    assert not BA.summary({"job_profile": d})["clean"]


def test_worse_names_checks_that_got_worse_with_why_and_what(monkeypatch):
    class Snap:
        @staticmethod
        def catalogue_doc():
            return {"checks": [{"id": "HC-1", "title": "One", "why_it_matters": "w", "next_step": "n"}]}
    monkeypatch.setattr(BA, "_health", lambda: Snap)
    out = BA.worse({"statuses": {"HC-1": "green", "HC-2": "red"}}, {"statuses": {"HC-1": "amber", "HC-2": "green"}})
    assert out == [{"check": "HC-1", "title": "One", "from": "green", "to": "amber", "why_it_matters": "w", "next_step": "n"}]


def test_score_records_the_health_score_after_the_package(tmp_path):
    run, store = tmp_path / "run", tmp_path / "store"
    run.mkdir(); store.mkdir()
    json.dump({"objects": {}}, open(run / "before_after.json", "w"))
    doc = BA.score(str(run), str(store), str(store), as_of="2026-12-01")
    assert set(doc["health"]["after"]) == {"score", "band", "coverage", "cap"} and doc["health"]["worse"] == []
    assert json.load(open(run / "before_after.json"))["health"]["as_of"] == "2026-12-01"


def test_the_sample_page_is_current_and_says_why_and_what():
    page = BA.page(BA.sample_doc(), sample=True)
    assert open(os.path.join(HERE, "beforeafter_sample.html")).read() == page
    for k in BA.KINDS.values():
        assert k[1] in page or k[1].replace("'", "&#x27;") in page
    assert "Made-up sample run" in page and "Health checks that got worse" in page
