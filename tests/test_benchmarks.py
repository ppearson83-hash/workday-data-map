"""ASM-007 benchmark library: every threshold cited, uncited ones fail, findings carry version and size fit."""
import copy, json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "assessment" / "benchmarks"))
sys.path.insert(0, str(ROOT / "assessment"))
import library  # noqa: E402

LIB = library.load()
PACKS = {p.stem: json.loads(p.read_text()) for p in (ROOT / "assessment" / "packs").glob("*.json")}


def test_every_pack_threshold_is_cited():
    for name, pack in PACKS.items():
        assert library.validate(pack, LIB) == [], name
    assert subprocess.run([sys.executable, str(ROOT / "assessment/benchmarks/library.py"), "validate"]).returncode == 0


def test_uncited_threshold_fails():
    pack = copy.deepcopy(PACKS["people"])
    pack["checks"][0]["green_max"] = 0.99          # differs from the library
    pack["checks"][1].pop("basis_ref")              # no reference at all
    pack["checks"][2]["params"] = {"new_cut": 4}    # a numeric param the entry does not cite
    pack["checks"][3]["basis_ref"] = "BM-NOPE"      # unknown entry
    errs = library.validate(pack, LIB)
    assert any("differs" in e for e in errs) and any("no basis_ref" in e for e in errs)
    assert any("new_cut=4 is uncited" in e for e in errs) and any("not in library" in e for e in errs)
    lib = copy.deepcopy(LIB)
    lib["by_id"]["BM-ORG-05"]["citation"] = " "
    lib["by_id"]["BM-ORG-06"]["population"] = {}
    errs = library.validate(PACKS["people"], lib)
    assert any("no citation" in e for e in errs) and any("population" in e for e in errs)


def test_findings_show_version_and_size_fit():
    import engine, synthetic
    rows, _ = synthetic.build()
    res = engine.run_pack(PACKS["people"], rows, "2026-12-01")
    assert res["library_version"] == LIB["version"]
    by = {r["id"]: r for r in res["results"]}
    assert all(r["benchmark"]["library"] == LIB["version"] for r in res["results"])
    assert by["ASM-ORG-04"]["benchmark"]["size_fit"] == "outside"   # Bain layers: 1,000+ workers
    assert "outside the population" in library.basis_line(by["ASM-ORG-04"])
    assert by["ASM-ORG-01"]["benchmark"]["size_fit"] == "fits"
    assert library.size_fit({"population": {"org_size_min": None, "org_size_max": None}}, None) == "unknown"


def test_types_match_catalogue_and_report_counts():
    rep = library.report(LIB)
    assert set(rep["catalogue_checks"]) == set(library.TYPES) and rep["catalogue_total"] == 62
    assert rep["catalogue_checks"]["heuristic"] == 19
    assert rep["built_total"] == sum(len(p["checks"]) for p in PACKS.values())
    for e in LIB["entries"]:
        assert e["type"] in library.TYPES and e["citation"].strip()
