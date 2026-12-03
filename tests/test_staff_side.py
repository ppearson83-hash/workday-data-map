"""TH-022: a staff-side pack. Is this tenant healthy for the people in it?"""
import importlib.util, json, pathlib, re, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "health" / "staffside"), str(ROOT / "health" / "dataconfig")]
import pack_run as run  # noqa: E402
import staff_sample as st  # noqa: E402
import staff_page  # noqa: E402
from pack_run import engine  # noqa: E402

PACK = run.load_pack(ROOT / "health/staffside/pack.json")
CAT = json.loads((ROOT / "backlog/health/checks.json").read_text())
NEW = ["HC-D-060", "HC-D-061", "HC-D-062", "HC-D-063"]
spec = importlib.util.spec_from_file_location("health_govern_ts", ROOT / "pipeline/health_govern.py")
hg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hg)


@pytest.fixture(scope="module")
def sample():
    rows, extra = st.build()
    return run.run(rows, extra, st.AS_OF, pack=PACK, salt="t")


def test_four_new_checks_with_a_catalogue_version_bump_pass_governance():
    ids = {c["id"] for c in CAT["checks"]}
    assert set(NEW) <= ids and [c["id"] for c in PACK["checks"]] == NEW + ["HC-D-016"]
    lock = json.loads((ROOT / "backlog/health/catalogue_lock.json").read_text())
    assert hg.version_key(CAT["catalogue_version"]) > hg.version_key(lock["history"][-2]["catalogue_version"])
    r = subprocess.run([sys.executable, str(ROOT / "pipeline/health_govern.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr  # tables exist, operations read-only, severity and pillar shares


def test_each_new_check_reads_only_sources_existing_checks_already_read():
    old = [c for c in CAT["checks"] if c["id"] not in NEW]
    tables = {t for c in old for t in c.get("tables", [])}
    sources = {(c["query"]["type"], c["query"]["source"]) for c in old}
    for c in (c for c in CAT["checks"] if c["id"] in NEW):
        assert set(c["tables"]) <= tables, c["id"]
        assert (c["query"]["type"], c["query"]["source"]) in sources, c["id"]
    # and the engine rules read only the event tables the existing event checks load, plus pay results
    for c in engine_pack()["checks"]:
        used = set(re.findall(r"\bFROM\s+([a-z_]+)", c["metric_sql"] + c["detail_sql"]))
        assert used <= {"bp_step", "pay_result", "run_date", "req"}, c["id"]


def engine_pack():
    return run.engine_pack("staff_side")


def test_planted_findings_are_found_exactly(sample):
    res = {r["id"]: r for r in sample["results"]}
    assert {k: r["status"] for k, r in res.items()} == st.PLANTED
    got = {x["id"]: (x["status"], x["metric"]) for r in sample["results"] for x in r.get("rules", [])}
    assert got == st.RULES
    st01 = res["HC-D-060"]["rules"][0]
    assert st01["population"] == 125  # the 12 hires are not staff requests
    exp = next(d for d in st01["detail"] if d["request_type"] == "expenses")
    assert exp["median_days"] == 7 and exp["n"] == 40 and exp["days_11_to_30"] + exp["over_30_days"] == 8


@pytest.mark.parametrize("level", engine.LEVELS)
def test_no_worker_manager_or_approver_id_at_any_output_level(level):
    rows, extra = st.build()
    pack = engine_pack()
    pack = dict(pack, checks=[dict(c, output_level=level) for c in pack["checks"]])
    res = engine.run_pack(pack, rows, st.AS_OF, extra=extra)
    text = json.dumps(res)
    ids = {r["id"] for r in rows} | {r["manager"] for r in rows if r.get("manager")} | \
          {r["approver"] for r in extra["bp_step"]} | {r["worker"] for r in extra["pay_result"]} | \
          {r["instance"] for r in extra["bp_step"]}
    assert not [i for i in ids if re.search(rf'"{re.escape(i)}"', text)]
    for r in res["results"]:
        assert not r.get("evidence") and "evidence_detail" not in r  # no rule lists anyone, even at restricted level
        for d in r["detail"]:  # counts, medians and age bands by request type or pay period only
            assert set(d) <= {"request_type", "period", "n", "median_days", "up_to_5_days", "days_6_to_10",
                              "days_11_to_30", "over_30_days", "reversed_or_redone", "sent_back", "with_retro", "with_error"}


def test_a_small_request_type_is_suppressed():
    rows, extra = st.build()
    steps = [s for s in extra["bp_step"] if not s["process"].startswith("Change")]
    steps += [dict(s, instance=f"X{i}", process="Change Legal Name") for i, s in enumerate(extra["bp_step"][:3])]
    r = {x["id"]: x for x in engine.run_pack(engine_pack(), rows, st.AS_OF, extra=dict(extra, bp_step=steps))["results"]}
    assert all(d["request_type"] != "personal data" for d in r["ASM-ST-01"]["detail"]) and r["ASM-ST-01"]["suppressed_groups"] >= 1


def test_the_new_checks_arrive_as_a_restatement_not_a_fall():
    script = f"""
import {{ trendOf }} from '{ROOT}/health/server.mjs';
import {{ simModel }} from '{ROOT}/health/whatif.mjs';
import {{ DEFAULT_CONFIG }} from '{ROOT}/health/score.mjs';
import fs from 'fs';
const cat = JSON.parse(fs.readFileSync('{ROOT}/health/catalogue.json'));
const NEW = new Set({json.dumps(NEW)});
const green = (keep) => Object.fromEntries(cat.checks.filter((c) => keep(c.id)).map((c) => [c.id, {{ status: 'green' }}]));
const hist = [{{ run_id: 'a', extracted_at: '2026-11-01T00:00:00Z', catalogue_version: '0.3', results: green((i) => !NEW.has(i)) }},
  {{ run_id: 'b', extracted_at: '2026-12-01T00:00:00Z', catalogue_version: cat.catalogue_version, results: green(() => true) }}];
console.log(JSON.stringify(trendOf(hist, simModel(DEFAULT_CONFIG, cat.checks), cat.catalogue_version, null)));
"""
    out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True).stdout
    before, after = json.loads(out)
    assert before["restated"] is True and after["restated"] is False
    assert before["score"] <= after["score"] and before["coverage"] < after["coverage"]  # fewer tested, not a fall


def test_page_has_every_insight_and_sample_is_current(sample):
    page = staff_page.render(sample, sample=True)
    assert page.count('class="ds-chart ds-card"') == 4 and page.count("ds-insight--") >= 5
    assert "Why it matters" in page and "What to do" in page
    assert (ROOT / "health/staffside/sample.html").read_text() == staff_page.sample()
    assert "HC-D-016" in page  # reused, shown as not run
