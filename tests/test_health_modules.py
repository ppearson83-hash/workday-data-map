"""health/packs/index.mjs and health/catalogue.mjs (what the /health function imports, no fs at runtime) must be
exactly what pipeline/health_modules.py writes from health/packs/*.json (not example.json) and health/catalogue.json."""
import importlib.util, json, os

ROOT = os.path.join(os.path.dirname(__file__), "..")
spec = importlib.util.spec_from_file_location("health_modules", os.path.join(ROOT, "pipeline", "health_modules.py"))
hm = importlib.util.module_from_spec(spec); spec.loader.exec_module(hm)


def test_generated_modules_are_up_to_date():
    for path, text in hm.outputs().items():
        assert open(path, encoding="utf-8").read() == text, f"{os.path.relpath(path, ROOT)} is stale: run python3 pipeline/health_modules.py"


def test_modules_hold_the_json():
    packs = [p for p in sorted(os.listdir(os.path.join(ROOT, "health", "packs"))) if p.endswith(".json")]
    assert "example.json" in packs
    for path, text in hm.outputs().items():
        body = text.split("export default ", 1)[1].rstrip().rstrip(";")
        value = json.loads(body)
        if path.endswith("index.mjs"):
            want = [json.load(open(os.path.join(ROOT, "health", "packs", p), encoding="utf-8")) for p in packs if p != "example.json"]
            assert value == want and all(v["pack"] != "example" for v in value)
        else:
            assert value == json.load(open(os.path.join(ROOT, "health", "catalogue.json"), encoding="utf-8"))


def test_catalogue_module_carries_the_why_of_every_check():
    text = hm.outputs()[os.path.join(hm.HEALTH, "catalogue.mjs")]
    checks = json.loads(text.split("export default ", 1)[1].rstrip().rstrip(";"))["checks"]
    from pipeline.health_checks import IMPACT_AREAS
    areas = set(IMPACT_AREAS)
    source = json.load(open(os.path.join(ROOT, "backlog", "health", "checks.json"), encoding="utf-8"))
    assert len(checks) == len(source["checks"] if isinstance(source, dict) else source)
    for c in checks:
        for k in ("why_it_matters", "business_risk", "affected", "next_step", "source", "impact_area"):
            assert isinstance(c.get(k), str) and c[k].strip(), f"{c['id']} has no {k}"
        assert c["impact_area"] in areas
