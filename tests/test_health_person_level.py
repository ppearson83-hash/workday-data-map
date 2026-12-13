"""TH-021: person-level checks carry legitimate reasons and a fair route for the worker found.

- the catalogue rule (pipeline/health_govern.py, rule "person") fails a restricted check with no reasons or no
  remediation naming the contact role and the no-pay-action statement, and a check that lists people but is not restricted;
- HC-D-020 counts a recorded "prefer not to say" as complete;
- HC-D-032 is green when every shared account is declared joint, from the declaration flag alone;
- the fix hints for HC-D-015 and HC-D-027 name who may contact the worker and offer no step that edits the worker's
  data or pay without the worker or an approved event.
All data is invented."""
import copy, json, pathlib, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "health"))
import health_govern as hg  # noqa: E402
import runner  # noqa: E402
import shared_accounts  # noqa: E402

CAT = json.loads((ROOT / "backlog/health/checks.json").read_text())
BY_ID = {c["id"]: c for c in CAT["checks"]}
SALT = b"invented-salt-for-tests-only-0001"


def test_committed_catalogue_passes_the_person_rule():
    assert hg.check_person(CAT) == []
    restricted = [c["id"] for c in CAT["checks"] if c["output_level"] == "restricted"]
    for i in ("HC-D-014", "HC-D-015", "HC-D-020", "HC-D-022", "HC-D-027", "HC-D-032", "HC-C-001"):
        assert i in restricted


def _one(edit, cid="HC-D-015"):
    cat = copy.deepcopy(CAT)
    edit(next(c for c in cat["checks"] if c["id"] == cid))
    return hg.check_person(cat)


@pytest.mark.parametrize("edit,want", [
    (lambda c: c.pop("legitimate_reasons"), "no legitimate_reasons"),
    (lambda c: c.update(legitimate_reasons=[]), "no legitimate_reasons"),
    (lambda c: c.update(legitimate_reasons=[" "]), "no legitimate_reasons"),
    (lambda c: c.pop("remediation"), "names no contact_role"),
    (lambda c: c["remediation"].update(contact_role=""), "names no contact_role"),
    (lambda c: c["remediation"].update(note="Payroll holds the payment until verified."), "does not say"),
    (lambda c: c.update(output_level="person"), "not one of"),
    (lambda c: c.pop("output_level"), "not one of"),
])
def test_a_restricted_check_without_reasons_or_a_fair_route_fails(edit, want):
    errs = _one(edit)
    assert len(errs) == 1 and errs[0].startswith("person: HC-D-015") and want in errs[0], errs


def test_a_check_that_lists_people_must_be_restricted():
    def lower(c):
        c["output_level"] = "organisation"
        c.pop("legitimate_reasons"); c.pop("remediation")
    assert any("lists people" in e for e in _one(lower))
    assert any("not restricted" in e for e in _one(lambda c: c.update(output_level="aggregate"), "HC-D-020"))
    # "No worker id" is not a list of people
    ok = {"checks": [dict(BY_ID["HC-D-060"], output_level="aggregate")]}
    assert hg.check_person(ok) == [] and "No wor" in BY_ID["HC-D-060"]["evidence"]
    for ev in ("Worker IDs, country.", "Hashed Workday IDs of the failing employee records.", "payee IDs, count.",
               "Worker ID pairs, rule hit.", "sample IDs (restricted)."):
        assert hg.check_person({"checks": [dict(BY_ID["HC-D-016"], evidence=ev)]}), ev


def test_governance_runs_the_person_rule():
    cat = copy.deepcopy(CAT)
    cat["checks"][0].pop("output_level")
    limits = json.loads((ROOT / "backlog/health/governance.json").read_text())
    errs = hg.govern(cat, None, limits, set(), {}, set(), with_version=False)
    assert any(e.startswith("person:") for e in errs)


def _emp_store_call(genders):
    rows = [{"workdayID": f"emp-{n}", "gender": g, "costCenter": {"id": "cc-1"}, "location": {"id": "loc-1"},
             "jobProfile": {"id": "jp-1"}, "supervisoryOrganization": {"id": "org-1"}} for n, g in enumerate(genders)]

    def call(tool, args):
        q = args["query"]
        bad = [r for r in rows if " WHERE " in q and any(r[f] in (None, "") for f in
                                                          ("gender", "costCenter", "location", "jobProfile", "supervisoryOrganization"))]
        got = bad if " WHERE " in q else rows
        return {"total": len(got), "rows": got[: args.get("limit", 50)]}
    return call


def test_hc_d_020_counts_prefer_not_to_say_as_complete():
    pack = json.loads((ROOT / "health/packs/people_data.json").read_text())
    chk = next(c for c in pack["checks"] if c["id"] == "HC-D-020")
    # the pack tests emptiness only, so a recorded value of any kind is complete
    assert "gender is empty" in chk["failing"]["args"]["query"] and "gender =" not in chk["failing"]["args"]["query"]
    pnts = {"descriptor": "Prefer not to say", "id": "inv-gender-pnts"}
    genders = [pnts] * 5 + [{"descriptor": "Invented A", "id": "inv-g-a"}] * 95
    r = runner.run_check(chk, _emp_store_call(genders), "2026-12-01")
    assert (r["status"], r["failing"], r["population"]) == ("green", 0, 100)
    r = runner.run_check(chk, _emp_store_call([None] * 5 + genders[5:]), "2026-12-01")
    assert r["status"] == "red" and r["failing"] == 5  # a real blank still counts
    assert any("prefer not to say" in x.lower() for x in BY_ID["HC-D-020"]["legitimate_reasons"])


def _acct(payee, n, joint):
    return {"payee": payee, "bank_id": "inv-bank", "account_number_masked": f"****{n:04d}", "iban_masked": None,
            "inactive": False, "joint_account_declared": joint}


def test_hc_d_032_is_green_when_every_shared_account_is_declared_joint():
    rows = [_acct("inv-p1", 1, True), _acct("inv-p2", 1, True), _acct("inv-p3", 2, False), _acct("inv-p4", 3, True)]
    r = shared_accounts.evaluate(rows, SALT)
    assert (r["status"], r["shared"], r["undeclared"]) == ("green", 1, 0)
    r = shared_accounts.evaluate(rows + [_acct("inv-p5", 2, True)], SALT)
    assert (r["status"], r["undeclared"]) == ("amber", 1)
    assert "****0002" not in json.dumps(r) and "inv-p" not in json.dumps(r)
    many = [_acct(f"inv-q{n}{s}", 10 + n, False) for n in range(3) for s in "ab"]
    assert shared_accounts.evaluate(many, SALT)["status"] == "red"
    # decided from the declaration flag alone: it reads only the catalogue's declared fields
    declared = tuple(f.split(".", 1)[1] for f in BY_ID["HC-D-032"]["query"]["fields"])
    assert declared == shared_accounts.FIELDS and "joint_account_declared" in declared
    with pytest.raises(ValueError):
        shared_accounts.evaluate([dict(_acct("inv-p1", 1, True), relationship="spouse")], SALT)
    with pytest.raises(ValueError):
        shared_accounts.evaluate(rows, b"short")


@pytest.mark.parametrize("cid", ["HC-D-015", "HC-D-027"])
def test_fix_hints_name_the_contact_role_and_offer_no_unilateral_edit(cid):
    c = BY_ID[cid]
    hint = c["fix_hint"].lower()
    assert c["remediation"]["contact_role"].split()[0].lower() in hint
    assert "not paused" in hint or "not changed" in hint
    for bad in ("holds the payment", "hold the payment", "block", "suspend", "terminate"):
        assert bad not in hint, bad
    assert hg.NO_PAY_ACTION in c["remediation"]["note"]
