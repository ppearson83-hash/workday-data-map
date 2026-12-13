"""TH-013: trend view and board one-pager. Synthetic scored runs only; nothing here reads a tenant."""
import json, os, pathlib, re, shutil, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
sys.path.insert(0, str(ROOT / "backlog" / "health"))
import onepager  # noqa: E402
import score as scoring  # noqa: E402

CAT = json.loads((ROOT / "backlog/health/checks.json").read_text())
IDS = [c["id"] for c in CAT["checks"]]
HASH = "a1b2c3d4e5f60718"  # an evidence hash: must never reach the page
WORKER = "inv-worker-0042"


def doc(run, at, statuses, catalogue_version=None):
    """A scored snapshot document as capture.py score writes it, with person-level evidence in the results."""
    results = {i: {"status": statuses.get(i, "green"), "evidence": [HASH], "detail": None, "worker": WORKER} for i in IDS}
    cat = dict(CAT, catalogue_version=catalogue_version or CAT["catalogue_version"])
    snap = {"run_id": run, "extracted_at": at, "as_of": at[:10], "scoring_version": "2.0", "catalogue_version": cat["catalogue_version"],
            "results": {i: {"status": r["status"]} for i, r in results.items()}}
    sc = scoring.score(cat, snap)
    snap["results"] = results
    return {"snapshot": snap, "score": sc, "score_runnable": sc, "moved": None, "trend": []}


def history():
    sev5 = [c["id"] for c in CAT["checks"] if c["severity"] == 5]
    skip_most = {i: "skipped" for i in IDS[: int(len(IDS) * 0.6)]}
    return [doc("r1", "2026-11-02T06:00:00Z", {}, catalogue_version="0.1"),          # restated: older catalogue
            doc("r2", "2026-11-09T06:00:00Z", skip_most),                            # coverage under 60%: not scored
            doc("r3", "2026-11-16T06:00:00Z", {sev5[0]: "red", IDS[3]: "amber"}),
            doc("r4", "2026-11-23T06:00:00Z", {sev5[1]: "skipped", IDS[5]: "red", IDS[7]: "red"})]


def store(tmp_path, docs):
    d = tmp_path / "store" / "snapshots"
    d.mkdir(parents=True)
    for x in docs:
        (d / f'{x["snapshot"]["run_id"]}.json').write_text(json.dumps(x))
    return str(tmp_path / "store")


def test_the_scores_table_marks_restated_and_unscored_runs(tmp_path):
    rows = onepager.scores_table(store(tmp_path, history()))
    assert [r["run_id"] for r in rows] == ["r1", "r2", "r3", "r4"]
    assert [r["restated"] for r in rows] == [True, False, False, False]
    assert rows[1]["score"] is None and rows[1]["coverage"] < 0.6
    assert all(set(r["pillars"]) == {"config", "data", "integration"} for r in rows)


def test_the_chart_reads_only_the_scores_and_marks_restated_and_low_coverage_runs():
    rows = onepager.scores_table(None, {d["snapshot"]["run_id"]: d for d in history()})
    svg = onepager.trend_svg(rows)
    assert svg.count('class="op-restated"') == 1 and svg.count('class="op-low"') == 1
    assert svg.count('class="op-line ') == 4  # overall and the three pillars
    assert svg.count('class="op-band ') == len(onepager._config()["bands"])
    # only the scores table: the same rows without any results give the same chart
    bare = [{k: r[k] for k in r} for r in rows]
    assert onepager.trend_svg(bare) == svg


def test_one_pager_numbers_match_the_scores_table_and_hold_no_person_data(tmp_path):
    docs = history()
    rows = onepager.scores_table(store(tmp_path, docs))
    m = onepager.model(docs[-1], rows)
    row = rows[-1]
    assert m["numbers"]["score"] == row["score"] == docs[-1]["score"]["score"]
    assert m["numbers"]["delta"] == row["score"] - rows[-2]["score"]
    tiles = {t["label"]: t for t in m["tiles"]}
    assert tiles["Score"]["value"] == str(row["score"]) and tiles["Score"]["note"] == row["band"]
    assert tiles["Coverage"]["value"] == f'{round(100 * row["coverage"])}%'
    assert tiles["Cap"]["value"] == ("none" if row["cap"] is None else str(row["cap"]))
    reasons = next(s for s in m["sections"] if s["heading"] == "What costs the most points")["items"]
    assert len(reasons) <= 4
    html = onepager.render(m)
    assert HASH not in html and WORKER not in html and "inv-worker" not in html
    assert not re.search(r"\b[0-9a-f]{16,}\b", html.split("<style>")[0] + html.split("</style>")[1])
    assert "not an audit opinion" in html and "Coverage by framework" in html
    titles = {c["id"]: c["title"] for c in CAT["checks"]}
    sev5 = [c["id"] for c in CAT["checks"] if c["severity"] == 5]
    assert titles[sev5[1]] in html  # the untested severity-5 check, by title
    # the restated first run makes the second-run comparison refuse
    m1 = onepager.model(docs[1], rows)
    assert m1["numbers"]["delta"] is None and "not comparable" in m1["tiles"][2]["note"]


def test_the_layout_takes_any_model_so_the_board_pack_can_reuse_it():
    m = {"title": "Board pack", "eyebrow": "x", "meta": "y", "tiles": [{"label": "Maturity", "value": "2", "note": "Defined"}],
         "chart": "", "sections": [{"heading": "Findings", "kind": "list", "items": ["<b>escaped</b>"]}], "statement": "s"}
    out = onepager.render(m)
    assert "&lt;b&gt;escaped&lt;/b&gt;" in out and "@page{size:A4" in out


def test_written_one_pager_stays_out_of_repositories(tmp_path):
    p = onepager.write(store(tmp_path, history()))
    assert p.endswith("onepager/r4.html") and os.path.exists(p)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    s = store(tmp_path / "repo", history())
    with pytest.raises(ValueError):
        onepager.write(s)


def test_one_pager_fits_one_a4_page(tmp_path):
    node = shutil.which("node")
    probe = subprocess.run([node or "node", "-e", "require('playwright')"], capture_output=True, cwd=ROOT) if node else None
    if not probe or probe.returncode:
        pytest.skip("playwright is not installed here")
    docs = history()
    page = tmp_path / "op.html"
    page.write_text(onepager.render(onepager.model(docs[-1], onepager.scores_table(None, {d["snapshot"]["run_id"]: d for d in docs}))))
    js = ("const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage();"
          f"await p.goto('file://{page}');const pdf=await p.pdf({{format:'A4'}});"
          "console.log((pdf.toString('latin1').match(/\\/Type\\s*\\/Page[^s]/g)||[]).length);await b.close();})()")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "1"
