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
    before = json.load(open(tmp_path / "capture_before.json"))["objects"]["location"]
    after = json.load(open(tmp_path / "capture_after.json"))["objects"]["location"]
    assert "FX_NEW" not in before and "FX_NEW" in after
    # The capture files hold a hash per record, not the records; only the records that differ are kept in full.
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in after.values())
    assert "Fixture New" not in open(tmp_path / "capture_after.json").read()
    doc = json.load(open(tmp_path / "before_after.json"))
    loc = doc["objects"]["location"]
    assert loc["added"] == ["FX_NEW"] and loc["after"] == loc["before"] + 1 and doc["clean"]
    assert doc["records"]["location"]["FX_NEW"]["before"] is None and doc["records"]["location"]["FX_NEW"]["after"]
    assert doc["run"]["page_reads"] == 2 and doc["run"]["before_read_at"] <= doc["run"]["after_read_at"]
    assert set(doc["kinds"]) == {"added", "changed", "knock_on", "outside", "removed"}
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
    assert set(doc["health"]["after"]) == {"score", "band", "coverage", "cap", "captured_from", "captured_to"}
    assert doc["health"]["worse"] == [] and doc["health"]["timing"] == []      # no run window: nothing to flag
    assert json.load(open(run / "before_after.json"))["health"]["as_of"] == "2026-12-01"


def test_the_sample_page_is_current_and_says_why_and_what():
    page = BA.page(BA.sample_doc(), sample=True)
    assert open(os.path.join(HERE, "beforeafter_sample.html")).read() == page
    for k in BA.KINDS.values():
        assert k[1] in page or k[1].replace("'", "&#x27;") in page
    assert "Made-up sample run" in page and "Health checks that got worse" in page


def test_only_keys_the_run_actually_wrote_count_as_the_package(tmp_path):
    led = runner.Ledger(str(tmp_path / "ledger.jsonl"))
    op = next(s for s in runner.package("foundation")["steps"] if s["id"] == "locations")["operation"]
    led.add(event="sending", operation=op, key="A"); led.add(event="sent", operation=op, key="A", outcome=200)
    led.add(event="sending", operation=op, key="B"); led.add(event="failed", operation=op, key="B", outcome=500)
    pkg = runner.package("foundation")
    assert BA.sent_keys(str(tmp_path), pkg) == {"location": {"A"}}
    before = {"location": {k: {"n": k} for k in "BCDE"}}
    after = {"location": {**{k: {"n": k + "2"} for k in "BCD"}, "E": {"n": "E"}, "A": {"n": "A"}}}
    d = BA.diff(before, after, BA.sent_keys(str(tmp_path), pkg))["location"]
    # B failed, C and D were never sent: their changes are someone else's, even though the file lists them.
    assert d["added"] == ["A"] and d["changed"] == [] and d["outside"] == ["B", "C", "D"]


def test_a_write_before_a_step_crashes_still_counts_as_the_package(tmp_path):
    class Garbled(Tenant):
        def soap(self, svc, body):
            status, out = super().soap(svc, body)
            return (200, b"not xml") if b"Put_Location_Response" in out else (status, out)
    try:
        runner.run(Garbled(apply=True, readback=back), req(), str(tmp_path), apply=True)
    except Exception:
        pass
    rep = json.load(open(tmp_path / "report.json"))["before_after"]
    assert rep["objects"]["location"]["added"] == 1 and rep["objects"]["location"]["outside"] == 0 and rep["clean"]


def test_an_apply_with_no_api_step_reads_nothing_and_records_no_error(tmp_path):
    runner.run(Fake(apply=True), req(steps=["companies"]), str(tmp_path), apply=True)
    rep = json.load(open(tmp_path / "report.json"))["before_after"]
    assert "error" not in rep and rep["objects"] == {}


def test_a_change_to_fields_the_run_does_not_own_is_a_change():
    before = {"location": {"A": {"name": "a", "_unowned": {"phone": "1"}}}}
    after = {"location": {"A": {"name": "a", "_unowned": {"phone": "2"}}}}
    assert BA.diff(before, after, {})["location"]["outside"] == ["A"]
    assert BA.diff(before, after, {"location": {"A"}})["location"]["changed"] == [{"key": "A", "fields": ["_unowned.phone"]}]


def test_the_comparison_counts_its_reads_and_stops_itself_not_the_apply(tmp_path):
    plain = Tenant(apply=True, readback=back)
    rc = runner.run(plain, req(), str(tmp_path / "ok"), apply=True)
    tight = Tenant(apply=True, readback=back)
    assert runner.run(tight, req(max_reads=1), str(tmp_path / "x"), apply=True) == rc
    assert len(tight.sent) == len(plain.sent) == 1
    assert tight.calls["read"] == plain.calls["read"] - 1          # the after read was not made
    rep = json.load(open(tmp_path / "x" / "report.json"))["before_after"]
    assert "max_reads" in rep["error"] and not (tmp_path / "x" / "before_after.json").exists()
    off = Tenant(apply=True, readback=back)
    assert runner.run(off, req(before_after=False), str(tmp_path / "off"), apply=True) == rc
    assert off.calls["read"] == plain.calls["read"] - 2 and not (tmp_path / "off" / "capture_before.json").exists()
    assert "switched off" in json.load(open(tmp_path / "off" / "report.json"))["before_after"]["error"]


def test_stores_captured_on_the_wrong_side_of_the_run_are_flagged():
    run = {"before_read_at": "2026-12-01T09:00:00Z", "after_read_at": "2026-12-01T09:05:00Z"}
    good_a = {"captured_from": "2026-12-01T10:00:00Z", "captured_to": "2026-12-01T10:30:00Z"}
    good_b = {"captured_from": "2026-11-30T10:00:00Z", "captured_to": "2026-11-30T10:30:00Z"}
    assert BA.timing(run, good_a, good_b) == []
    bad = BA.timing(run, {"captured_from": "2026-12-01T09:01:00Z", "captured_to": "2026-12-01T10:00:00Z"},
                    {"captured_from": "2026-11-30T10:00:00Z", "captured_to": "2026-12-01T09:03:00Z"})
    assert [t["store"] for t in bad] == ["after", "before"] and all(t["why_it_matters"] and t["next_step"] for t in bad)
    # 10:30 at +01:00 is 09:30 UTC: before the run's last read.
    late = {"after_read_at": "2026-12-01T09:40:00Z"}
    assert [t["store"] for t in BA.timing(late, {"captured_from": "2026-12-01T10:30:00+01:00"})] == ["after"]
    assert BA.timing(run, {"captured_from": "2026-12-01T09:05:00.5Z"}) == []


def test_a_count_that_follows_from_the_packages_own_profiles_is_a_knock_on():
    before = {"job_family": {"F": {"name": "f", "_unowned": {"job profiles in the family": 1}},
                             "G": {"name": "g", "_unowned": {"job profiles in the family": 1}}},
              "job_profile": {}}
    after = {"job_family": {"F": {"name": "f", "_unowned": {"job profiles in the family": 2}},
                            "G": {"name": "g2", "_unowned": {"job profiles in the family": 2}}},
             "job_profile": {"P": {"title": "p"}}}
    from tb.objects import job_family
    derived = {"job_family": job_family.DERIVED_UNOWNED}
    d = BA.diff(before, after, {"job_profile": {"P"}}, derived)
    # F only gained a profile: the package's knock-on. G was also renamed: someone else's change.
    assert d["job_family"]["knock_on"] == [{"key": "F", "fields": ["_unowned.job profiles in the family"]}]
    assert d["job_family"]["outside"] == ["G"] and d["job_profile"]["added"] == ["P"]
    assert BA.summary(d)["kinds"]["knock_on"]["why_it_matters"]
    # A run that wrote nothing has no knock-on: the count changed for another reason.
    assert BA.diff(before, after, {}, derived)["job_family"]["outside"] == ["F", "G"]
