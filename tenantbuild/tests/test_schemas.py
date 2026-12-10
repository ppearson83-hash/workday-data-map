"""TB-012: Workday schemas are fetched at run time, checked by hash, and never kept in the repository."""
import hashlib, io, json, os, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tb import runner, schemas   # noqa: E402

# a tiny WSDL of our own, shaped like Workday's, for the fetch and hash logic (not a Workday schema)
WSDL = (b'<wsdl:definitions xmlns:wsdl="http://schemas.xmlsoap.org/wsdl/" xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        b'xmlns:wd="urn:com.workday/bsvc"><wsdl:types><xsd:schema targetNamespace="urn:com.workday/bsvc">'
        b'<xsd:element name="Put_Thing_Request" type="wd:Put_Thing_RequestType"/>'
        b'<xsd:complexType name="Put_Thing_RequestType"><xsd:sequence><xsd:element name="Name" type="xsd:string"/>'
        b'</xsd:sequence></xsd:complexType></xsd:schema></wsdl:types></wsdl:definitions>')


class Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def fake_opener(blob, seen):
    def op(u, timeout=None):
        seen.append(u); return Resp(blob)
    return op


@pytest.fixture
def one_op(monkeypatch, tmp_path):
    monkeypatch.setenv("TB_SCHEMA_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(schemas, "_wsdl", {})
    text = schemas.subset(WSDL, ["Put_Thing_Request"])
    entry = {"service": "Things", "version": "v45.0", "elements": ["Put_Thing_Request"],
             "sha256": hashlib.sha256(text.encode()).hexdigest(), "wsdl_sha256": hashlib.sha256(WSDL).hexdigest()}
    monkeypatch.setattr(schemas, "catalogue", lambda: {"Things.Put_Thing": entry})
    return entry, text


def test_no_workday_schema_files_in_the_repo():
    assert not os.path.exists(os.path.join(HERE, "schemas"))
    for root, _, files in os.walk(HERE):
        assert not [f for f in files if f.endswith((".xsd", ".wsdl"))], root


def test_every_checked_operation_has_a_source_and_hash():
    for op, e in schemas.catalogue().items():
        assert op.split(".")[0] == e["service"] and e["elements"] and len(e["sha256"]) == 64 == len(e["wsdl_sha256"])
        assert schemas.url(e).startswith(schemas.HOST)


def test_ops_and_eib_steps_all_have_a_schema_entry():
    from tb import client as C
    cat = schemas.catalogue()
    assert set(C.write_ops()) <= set(cat)
    eib = {s["operation"] for p in runner.catalogue()["packages"] for s in p["steps"] if s["method"] == "eib" and s["status"] == "ready"}
    assert eib <= set(cat)


def test_fetch_cut_hash_and_cache(one_op):
    entry, text = one_op
    seen = []
    assert schemas.load("Things.Put_Thing", fake_opener(WSDL, seen)) == text
    assert seen == [schemas.HOST + "Things/v45.0/Things.wsdl"]
    schemas._wsdl.clear()
    assert schemas.load("Things.Put_Thing", fake_opener(b"never read", seen)) == text and len(seen) == 1   # from the cache


def test_changed_schema_is_refused_before_parsing(one_op, monkeypatch):
    changed = WSDL.replace(b'name="Name"', b'name="Title"')
    parsed = []
    monkeypatch.setattr(schemas, "subset", lambda *a: parsed.append(1) or "")
    with pytest.raises(schemas.SchemaUnavailable, match="WSDL Workday publishes has changed"):
        schemas.load("Things.Put_Thing", fake_opener(changed, []))
    assert parsed == []


def test_changed_slice_is_refused(one_op):
    entry, _ = one_op
    entry["sha256"] = "0" * 64
    with pytest.raises(schemas.SchemaUnavailable, match="schema Workday publishes has changed"):
        schemas.load("Things.Put_Thing", fake_opener(WSDL, []))


def test_redirects_and_odd_names_are_refused(one_op):
    class Moved(Resp):
        def geturl(self): return "http://elsewhere.example/x.wsdl"
    with pytest.raises(schemas.SchemaUnavailable, match="another address"):
        schemas._fetch(schemas.HOST + "Things/v45.0/Things.wsdl", lambda u, timeout=None: Moved(WSDL))
    h = schemas._NoRedirect()
    with pytest.raises(schemas.SchemaUnavailable, match="redirect"):
        h.redirect_request(None, None, 302, "Found", {}, "http://elsewhere.example/")
    for bad in ({"service": "../x", "version": "v45.0"}, {"service": "Things", "version": "v45.0/../../x"}):
        with pytest.raises(schemas.SchemaUnavailable, match="plain name"):
            schemas.url(bad)


def test_tampered_cache_is_fetched_again(one_op, tmp_path):
    entry, text = one_op
    p = tmp_path / "cache" / "Things.Put_Thing.xsd"
    p.parent.mkdir(parents=True); p.write_text(text.replace("Name", "Anything"))
    seen = []
    assert schemas.load("Things.Put_Thing", fake_opener(WSDL, seen)) == text and seen


def test_cache_inside_the_repo_is_refused(monkeypatch):
    for d in (os.path.join(HERE, "schemas"), os.path.dirname(HERE)):   # inside the repo, or the repo root itself
        monkeypatch.setenv("TB_SCHEMA_CACHE", d)
        with pytest.raises(schemas.SchemaUnavailable, match="outside the repository"):
            schemas.cache_dir()


def test_unknown_host_and_network_failure(one_op, monkeypatch):
    with pytest.raises(schemas.SchemaUnavailable):
        schemas._fetch("https://example.com/x.wsdl")
    def boom(u, timeout=None):
        raise OSError("no network")
    with pytest.raises(schemas.SchemaUnavailable, match="could not get"):
        schemas.load("Things.Put_Thing", boom)


def test_runner_blocks_writes_when_the_schema_is_unavailable(monkeypatch, tmp_path):
    sys.path.insert(0, os.path.join(HERE, "tests"))
    import test_tenantbuild as tt
    def gone(op, opener=None):
        raise schemas.SchemaUnavailable("offline")
    monkeypatch.setattr(runner, "schema_text", gone)
    fake = tt.Fake(apply=True)
    assert runner.run(fake, tt.req(), str(tmp_path), apply=True) == 1
    rep = json.load(open(tmp_path / "report.json"))["steps"][0]
    assert fake.sent == [] and all(i["action"] in ("blocked", "same") for i in rep["items"])
    assert any("schema is not available" in i.get("reason", "") for i in rep["items"])


def test_a_download_cut_short_is_tried_again_and_a_real_change_still_refused(one_op):
    entry, text = one_op
    class Short(Resp):
        headers = {"Content-Length": str(len(WSDL))}
    calls = []
    def flaky(u, timeout=None):   # first a truncated transfer, then the whole file
        calls.append(u)
        return Short(WSDL[:100] if len(calls) == 1 else WSDL)
    assert schemas.load("Things.Put_Thing", flaky) == text and len(calls) == 2
    schemas._wsdl.clear()
    for p in os.listdir(os.environ["TB_SCHEMA_CACHE"]):
        os.remove(os.path.join(os.environ["TB_SCHEMA_CACHE"], p))
    calls.clear()
    changed = WSDL.replace(b"Put_Thing", b"Put_Thing2")
    with pytest.raises(schemas.SchemaUnavailable, match="Things WSDL Workday publishes has changed"):
        schemas.load("Things.Put_Thing", fake_opener(changed, calls))
    assert len(calls) == 2   # the same wrong hash twice is a real change
