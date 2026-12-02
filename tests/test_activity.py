"""Agent use, delegated access and per-person timeline (activity/, ACT-001..003). Synthetic fixture only."""
import json
from pathlib import Path

import pytest

from activity import build, page

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "activity/fixtures/synthetic_capture.json"


@pytest.fixture(scope="module")
def cap():
    return json.loads(FIX.read_text())


@pytest.fixture(scope="module")
def m(cap):
    return build.model(cap)


def test_fixture_is_synthetic(cap):
    assert cap["synthetic"] is True


def test_agent_status_from_registrations(m):
    st = {a["agent"]: a for a in m["agents"]}
    assert st["Self-Service Agent"]["status"] == "active"
    assert st["Self-Service Agent"]["skills_enabled"] == ["Guide", "Policy Intelligence"]
    assert st["Self-Service Agent"]["skills_disabled"] == ["ESS - Payroll - Base"]
    assert st["Payroll Agent"]["status"] == "registered_inactive"
    assert st["Recruiting Agent"]["status"] == "available"
    assert [a["status"] for a in m["agents"]] == ["active", "registered_inactive", "available"]


def test_token_descriptor_parsed():
    t = build.parse_token({"oAuth20RefreshToken": {"descriptor": "Refresh Token belonging to ab / A B for My Client for HR"}, "createdMoment": "x"})
    assert t["account"] == "ab / A B" and t["api_client"] == "My Client for HR"


def test_clients_split_delivered_from_customer(m):
    by = {c["api_client"]: c for c in m["clients"]}
    assert by["Recruiting System Internal Client"]["delivered"] is True
    assert by["Example Copilot Connector"]["accounts"] == ["adoe / Alex Doe", "bsmith / Bo Smith"]
    assert by["Example Nightly Script"]["non_expiring"] == 1
    assert [c["delivered"] for c in m["clients"]][-1] is True  # customer clients first


def test_account_patterns(m):
    k = {a["account"]: a for a in m["accounts"]}
    assert k["adoe / Alex Doe"]["kind"] == "person_and_agent"
    assert (k["adoe / Alex Doe"]["interactive"], k["adoe / Alex Doe"]["delegated"], k["adoe / Alex Doe"]["failed"]) == (1, 2, 1)
    assert k["cfin / Casey Finch"]["kind"] == "agent_only"
    assert k["bsmith / Bo Smith"]["kind"] == "interactive"
    assert k["ISU Example Payroll Extract"]["kind"] == "system"
    assert k["adoe / Alex Doe"]["api_clients"] == ["Example Copilot Connector"]


def test_timeline_merges_sources_newest_first(m):
    ev = m["timelines"]["adoe / Alex Doe"]
    assert [e["at"] for e in ev] == sorted((e["at"] for e in ev), reverse=True)
    kinds = {e["kind"] for e in ev}
    assert kinds == {"signon", "delegated", "grant", "process", "agent_process", "failed"}
    agent = next(e for e in ev if e["kind"] == "agent_process")
    assert "Self-Service Agent" in agent["detail"]
    behalf = next(e for e in ev if e["title"] == "Started Expense Report")
    assert behalf["detail"] == "by Bo Smith on their behalf"
    assert next(e for e in m["timelines"]["bsmith / Bo Smith"] if e["title"] == "Started Expense Report")["detail"] == "on behalf of Alex Doe"


def test_every_finding_has_why_and_todo(m):
    assert {f["id"] for f in m["findings"]} == {"ACT-F1", "ACT-F2", "ACT-F3", "ACT-F4"}
    for f in m["findings"]:
        assert f["found"] and f["why"] and f["todo"]


def test_page_renders_and_escapes(m):
    html = page.render(m)
    assert "Synthetic sample data" in html and "PRIVATE" not in html
    assert 'id="act-data"' in html and "</script><" not in html.split('id="act-data">', 1)[1].split("</script>", 1)[0]
    assert "style=" not in html.split("<style>", 1)[0] + html.split("</style>", 1)[1]


def test_page_rejects_finding_without_why(m):
    bad = dict(m, findings=[{"id": "X", "status": "info", "title": "t", "found": "f", "why": "", "todo": "d"}])
    with pytest.raises(ValueError):
        page.render(bad)


def test_real_capture_never_written_into_repo(tmp_path):
    with pytest.raises(SystemExit):
        build.guard_out(ROOT / "activity/out", {"synthetic": False})
    with pytest.raises(SystemExit):  # a copied fixture keeps its flag, so the flag alone is not enough
        build.guard_out(ROOT / "activity/out", {"synthetic": True})
    build.guard_out(tmp_path, {"synthetic": False})  # outside the repo is fine
    build.guard_out(ROOT / "activity/out", {"synthetic": True}, from_fixture=True)


def test_hostile_and_incomplete_rows(cap):
    import copy
    c = copy.deepcopy(cap)
    c["allSystemAccountSignons"]["rows"] += [
        {"sign_OnTime": "2030-01-15T05:00:00Z", "systemAccount1": {"descriptor": "x / <!--<script>"}, "authenticationType": {"descriptor": "SAML"}, "requestOriginator": {"descriptor": "UI"}},
        {"sign_OnTime": "2030-01-15T05:00:00Z", "authenticationType": {"descriptor": "SAML"}},
        {"systemAccount1": {"descriptor": "adoe / Alex Doe"}, "authenticationType": {"descriptor": "SAML"}, "requestOriginator": {"descriptor": "UI"}}]
    c["blocked"] = {"x": {"error": "WQL error"}}
    m = build.model(c)
    html = page.render(m)
    data = html.split('id="act-data">', 1)[1].split("</script>", 1)[0]
    assert "<" not in data and json.loads(data)["x / <!--<script>"]


def test_shared_names_get_no_process_events(cap):
    import copy
    c = copy.deepcopy(cap)
    c["allSystemAccountSignons"]["rows"].append({"sign_OnTime": "2030-01-15T05:00:00Z", "systemAccount1": {"descriptor": "adoe2 / Alex Doe"},
                                                 "authenticationType": {"descriptor": "SAML"}, "requestOriginator": {"descriptor": "UI"}})
    m = build.model(c)
    assert m["ambiguous_names"] == ["Alex Doe"]
    assert not any(e["source"] == "bp_events" for e in m["timelines"]["adoe / Alex Doe"] + m["timelines"]["adoe2 / Alex Doe"])


def test_sources_catalogue_is_query_only():
    src = json.loads((ROOT / "activity/sources.json").read_text())
    ids = [s["id"] for s in src["sources"]]
    assert len(ids) == len(set(ids))
    for s in src["sources"]:
        assert s["status"] in {"verified", "blocked", "untested"} and s["query"].startswith("SELECT")
        assert s["question"] in {"first_party_agents", "delegated_access", "audit_timeline"}
