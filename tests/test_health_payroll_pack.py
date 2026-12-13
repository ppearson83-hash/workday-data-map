"""TH-009: the payroll pack on invented payroll rows. Nothing here is real: names, banks and amounts are made up."""
import json, pathlib, re, subprocess, sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "health"))
import evidence  # noqa: E402
import payroll_pack as pp  # noqa: E402

SALT = "inv-salt-for-tests-only-0123456789abcdef"
AS_OF = "2031-03-10"
IBAN_A, IBAN_B = "XX12INVENTED0000000001", "XX12INVENTED0000000002"
AMOUNTS = ("4321.98", "-87.65", "1234567.89")


def raw():
    w = [f"inv-w{i:03d}" for i in range(40)]
    return {
        "payments": [{"pay_group": "inv-pg1", "payment_date": "2031-03-01", "settled_date": "2031-02-28", "canceled": False}] * 8
        + [{"pay_group": "inv-pg1", "payment_date": "2031-03-09", "settled_date": None, "canceled": False},
           {"pay_group": "inv-pg1", "payment_date": "2031-03-01", "settled_date": None, "canceled": True}],
        "minimum_wage": [{"worker": x, "work_location": "Ruritania", "hourly_rate": 20, "minimum_rate": 12} for x in w[:30]]
        + [{"worker": w[30], "work_location": "Ruritania", "hourly_rate": 11.5, "minimum_rate": 12}],
        "payment_elections": [{"worker": w[1], "bank_id": "inv-bank", "account_number": "99887766", "iban": IBAN_A,
                               "changed_moment": "2031-02-27", "changed_by_self": False, "event_id": None, "pay_date": "2031-03-01"},
                              {"worker": w[2], "bank_id": "inv-bank", "account_number": "11223344", "iban": IBAN_B,
                               "changed_moment": "2031-01-02", "changed_by_self": True, "event_id": "inv-e1", "pay_date": "2031-03-01"}],
        "pay_results": [{"worker": x, "pay_group": "inv-pg1", "period_end": "2031-02-28", "net_amount": AMOUNTS[0],
                         "gross_amount": "5000", "status": "Complete", "on_purpose": False} for x in w[:38]]
        + [{"worker": w[38], "pay_group": "inv-pg1", "period_end": "2031-02-28", "net_amount": AMOUNTS[1], "gross_amount": "100",
            "status": "Complete", "on_purpose": False},
           {"worker": w[39], "pay_group": "inv-pg1", "period_end": "2031-02-28", "net_amount": "0", "gross_amount": "100",
            "status": "Complete", "on_purpose": True}],
        "payroll_inputs": [{"entered_by": w[5], "approved_by": w[6], "period_end": "2031-02-28"},
                           {"entered_by": w[5], "approved_by": w[5], "period_end": "2031-02-28"}],
        "settlement_accounts": [{"payee": w[10], "bank_id": "inv-bank", "account_number": "55554444", "iban": IBAN_A,
                                 "inactive": False, "joint_account_declared": False},
                                {"payee": w[11], "bank_id": "inv-bank", "account_number": "55554444", "iban": IBAN_A,
                                 "inactive": False, "joint_account_declared": False},
                                {"payee": w[12], "bank_id": "inv-bank", "account_number": "12121212", "iban": IBAN_B,
                                 "inactive": False, "joint_account_declared": True},
                                {"payee": w[13], "bank_id": "inv-bank", "account_number": "12121212", "iban": IBAN_B,
                                 "inactive": False, "joint_account_declared": True}],
        "pay_group_totals": [{"pay_group": "inv-pg1", "period_end": "2031-01-31", "gross_amount": AMOUNTS[2], "net_amount": "900000",
                              "headcount_paid": 40},
                             {"pay_group": "inv-pg1", "period_end": "2031-02-28", "gross_amount": "1300000", "net_amount": "920000",
                              "headcount_paid": 40}],
        "off_cycle": [{"worker": w[3], "type": "manual", "payment_date": "2031-02-20", "initiated_by": w[7], "approved_by": w[8]}],
        "withholding_orders": [{"worker": w[4], "status": "Active", "arrears_balance": "250", "arrears_since": "2031-02-20"}],
    }


@pytest.fixture
def on(tmp_path, monkeypatch):
    cfg = tmp_path / "pp.json"
    cfg.write_text(json.dumps({"enabled": True, "gates": []}))
    monkeypatch.setattr(pp, "CONFIG", str(cfg))
    store = tmp_path / "store"
    store.mkdir()
    return str(store), evidence.EvidenceWriter(str(store), SALT)


def test_the_reduced_extract_holds_no_account_iban_amount_or_worker_id(on):
    store, w = on
    red = pp.reduce(raw(), w)
    text = json.dumps(red)
    for v in (IBAN_A, IBAN_B, "55554444", "99887766", *AMOUNTS, "inv-w0"):
        assert v not in text
    path = pp.write(dict(red, run_id="r1"), store, "reduced")
    assert all(v not in pathlib.Path(path).read_text() for v in (IBAN_A, "55554444", AMOUNTS[0]))
    with pytest.raises(pp.Refused):
        pp.stored_ok({"pay_results": [{"net_amount": 1}]})
    with pytest.raises(pp.Refused):
        pp.stored_ok({"note": f"paid into {IBAN_A}"})


def test_planted_payroll_cases_are_found_from_signs_ratios_and_keys(on):
    store, w = on
    doc = pp.run(pp.reduce(raw(), w), store, "r1", AS_OF)
    c = doc["checks"]
    assert (c["HC-D-025"]["failing"], c["HC-D-025"]["status"]) == (1, "amber")
    assert (c["HC-D-026"]["failing"], c["HC-D-026"]["status"]) == (1, "red")
    assert (c["HC-D-027"]["failing"], c["HC-D-027"]["status"]) == (1, "red")
    assert (c["HC-D-028"]["failing"], c["HC-D-028"]["status"]) == (1, "amber")  # the on-purpose $0 check is excused
    assert (c["HC-D-029"]["failing"], c["HC-D-029"]["status"]) == (1, "amber")
    assert (c["HC-D-032"]["failing"], c["HC-D-032"]["shared"], c["HC-D-032"]["status"]) == (1, 2, "amber")  # joint one is green
    assert c["HC-D-034"]["status"] == "amber" and c["HC-D-035"]["status"] == "red"  # 1 off-cycle per 40 paid = 25 per 1,000
    assert (c["HC-D-036"]["failing"], c["HC-D-036"]["status"]) == (1, "amber")
    for cid in ("HC-C-021", "HC-C-022", "HC-D-033", "HC-I-015", "HC-D-030"):
        assert c[cid]["status"] == "skipped"


def test_swing_is_a_percentage_never_a_total(on):
    store, w = on
    red = pp.reduce(raw(), w)
    row = red["pay_group_swings"]["inv-pg1"][0]
    assert set(row) == {"period_end", "gross_change_pct", "net_change_pct", "headcount_change_pct"}
    assert row["gross_change_pct"] == pytest.approx(5.3, abs=0.1)
    assert pp.checks(red, AS_OF)["HC-D-034"]["status"] == "amber"


def test_person_findings_are_restricted_cases_and_results_hold_counts(on):
    store, w = on
    doc = pp.run(pp.reduce(raw(), w), store, "r1", AS_OF)
    cat = pp.catalogue()
    for cid in ("HC-D-026", "HC-D-027", "HC-D-032"):
        r = doc["checks"][cid]
        assert cat[cid]["output_level"] == "restricted" and r["case"]["level"] == "restricted"
        lst = evidence.read_person_list(store, "r1", cid, "restricted")
        assert lst["ids"] and all(re.fullmatch(r"(?:h:)?[0-9a-f]{16,64}", x) for x in lst["ids"])
    assert not re.search(r"inv-w\d{3}", json.dumps(doc))


def test_payroll_audit_exceptions_run_through_the_native_audit_rule(on, tmp_path):
    store, w = on
    exp = tmp_path / "exports"
    exp.mkdir()
    (exp / "payroll_audit_exceptions.csv").write_text("Severity,Worker,Problem,Solution\nWarning,inv-w001,inv problem,inv fix\n")
    doc = pp.run(pp.reduce(raw(), w), store, "r2", AS_OF, audits=str(exp))
    r = doc["checks"]["HC-D-037"]
    assert r["rule_type"] == "NativeAudit" and r["counts"]["Warning"] == 1
    missing = pp.run(pp.reduce(raw(), w), store, "r3", AS_OF)["checks"]["HC-D-037"]
    assert missing["status"] == "error"  # unreadable is an error, never green


def test_the_pack_is_off_by_default_and_held_to_its_gates(tmp_path):
    cfg = pp.config()
    assert {g["row"] for g in cfg["gates"]} == {"SEC-010", "ASM-003", "ASM-019"}
    if cfg["enabled"]:
        tests = [t for g in cfg["gates"] for t in g["tests"]]
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests], cwd=ROOT,
                           capture_output=True, text=True)
        assert r.returncode == 0, "the payroll pack is enabled but a gate fails:\n" + r.stdout[-2000:]
    else:
        with pytest.raises(pp.PackDisabled):
            pp.run({}, str(tmp_path), "r", AS_OF)


def test_payroll_results_are_refused_inside_a_repository(on):
    _, w = on
    with pytest.raises(ValueError):
        pp.write({"run_id": "x"}, str(ROOT / "nope"), "results")
