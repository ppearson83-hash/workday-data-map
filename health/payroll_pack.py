#!/usr/bin/env python3
"""Payroll pack (TH-009): pay results, payments, elections, minimum wage and shared accounts, behind the SEC-010 wall.

Payroll reads the most sensitive data in the tenant, so the pack works in two steps and the first one is the wall:

1. `reduce(raw, writer)` runs where the payroll extract is read (the connector pull or an export folder). It keeps only
   the fields in INPUTS, keys every worker, payee and bank account with the tenant's evidence salt (TH-017
   `EvidenceWriter.hash_key`), and turns pay values into signs, ratios and bands before anything is written: net pay
   becomes its sign, an hourly rate becomes its ratio to the minimum wage, pay group totals become the period-on-period
   change in percent. `stored_ok()` refuses a reduced document that still holds an amount, an account number, an IBAN or
   a raw worker id, and `write()` calls it.
2. `run(reduced, ...)` scores the checks from the reduced document only:
   HC-D-025 payments past pay date and unsettled, HC-D-026 below minimum wage, HC-D-027 payment elections changed
   near pay date, HC-D-028 negative or zero net pay, HC-D-029 inputs without independent approval, HC-D-032 shared bank
   accounts (health/shared_accounts.py), HC-D-034 gross-to-net swing, HC-D-035 off-cycle volume, HC-D-036 orders in
   arrears, and HC-D-037 Payroll Audit Exceptions through the TH-002 NativeAudit rule type (no custom code).
   HC-D-030, HC-D-031 and HC-I-002 already run in their packs (people_data, area_comp_pay, area_integrations);
   HC-C-021, HC-C-022, HC-D-033 and HC-I-015 are listed as not runnable (no reduced source yet).

Person-level findings (HC-D-026, HC-D-027, HC-D-032 and the other restricted checks) go to the restricted level as
salted keys through the evidence writer; results hold counts. The pack is off by default: health/payroll_pack.json says
`enabled: false` until its gates (SEC-010 wall, ASM-003, ASM-019) pass on a real run, and `run` raises PackDisabled.

    python3 health/payroll_pack.py reduce <raw dir> <store> --run-id R   # in the private store only
    python3 health/payroll_pack.py run <store> --run-id R [--as-of D] [--audits <export dir>]
"""
import argparse, datetime as dt, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "assessment"))
import shared_accounts  # noqa: E402

CONFIG = os.path.join(HERE, "payroll_pack.json")
CATALOGUE = os.path.join(ROOT, "backlog", "health", "checks.json")

# What the reducer reads from each payroll source; every other column is dropped before anything is kept.
INPUTS = {
    "payments": ("pay_group", "payment_date", "settled_date", "canceled"),
    "minimum_wage": ("worker", "work_location", "hourly_rate", "minimum_rate"),
    "payment_elections": ("worker", "bank_id", "account_number", "iban", "changed_moment", "changed_by_self", "event_id", "pay_date"),
    "pay_results": ("worker", "pay_group", "period_end", "net_amount", "gross_amount", "status", "on_purpose"),
    "payroll_inputs": ("entered_by", "approved_by", "period_end"),
    "settlement_accounts": ("payee", "bank_id", "account_number", "iban", "inactive", "joint_account_declared"),
    "pay_group_totals": ("pay_group", "period_end", "gross_amount", "net_amount", "headcount_paid"),
    "off_cycle": ("worker", "type", "payment_date", "initiated_by", "approved_by"),
    "withholding_orders": ("worker", "status", "arrears_balance", "arrears_since"),
}
NOT_RUNNABLE = {
    "HC-C-021": "pay component GL mapping is a SOAP read with no reduced source yet",
    "HC-C-022": "period schedules and holiday calendars are a SOAP read with no reduced source yet",
    "HC-D-033": "payroll journals need the ledger totals, which the wall does not let into the extract yet",
    "HC-I-015": "PECI audit needs the vendor's file, outside the tenant",
}
ELSEWHERE = {"HC-D-030": "people_data", "HC-D-031": "area_comp_pay", "HC-I-002": "area_integrations"}
NEAR_PAY_DAYS = 5
# A stored payroll document may hold no value like these (SEC-010): amounts, account numbers, IBANs, raw worker ids.
FORBIDDEN_KEY = re.compile(r"amount|balance|rate$|account_number|iban|salary|^worker$|^payee$|entered_by|approved_by|initiated_by", re.I)
IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")


class PackDisabled(Exception):
    """The payroll pack is off (health/payroll_pack.json) until the SEC-010 wall passes."""


class Refused(Exception):
    """A reduced payroll document still holds a value the wall keeps out."""


def config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _day(v):
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _sign(v):
    n = _num(v)
    return None if n is None else "negative" if n < 0 else "zero" if n == 0 else "positive"


def _pct(new, old):
    a, b = _num(new), _num(old)
    return None if a is None or not b else round(100.0 * (a - b) / abs(b), 1)


def reduce(raw, writer):
    """raw: {source: [row, ...]} with the INPUTS columns. Returns the reduced document: keys, signs, ratios and bands."""
    k = lambda v, kind: writer.hash_key(v, kind) if v not in (None, "") else None
    acct = lambda r: k("|".join(str(r.get(f) or "") for f in ("bank_id", "account_number", "iban")), "bank")
    rows = {s: [{f: r.get(f) for f in INPUTS[s]} for r in raw.get(s) or []] for s in INPUTS}
    out = {"sources": sorted(s for s in INPUTS if s in raw)}
    out["payments"] = [{"pay_group": r["pay_group"], "payment_date": r["payment_date"], "settled_date": r["settled_date"],
                        "canceled": bool(r["canceled"])} for r in rows["payments"]]
    out["minimum_wage"] = []
    for r in rows["minimum_wage"]:
        rate, floor = _num(r["hourly_rate"]), _num(r["minimum_rate"])
        out["minimum_wage"].append({"worker_key": k(r["worker"], "worker"), "work_location": r["work_location"],
                                    "ratio": round(rate / floor, 3) if rate is not None and floor else None})
    out["payment_elections"] = [{"worker_key": k(r["worker"], "worker"), "account_key": acct(r),
                                 "days_before_pay": (_day(r["pay_date"]) - _day(r["changed_moment"])).days
                                 if _day(r["pay_date"]) and _day(r["changed_moment"]) else None,
                                 "changed_by_self": r["changed_by_self"] is True, "has_event": bool(r["event_id"])}
                                for r in rows["payment_elections"]]
    out["pay_results"] = [{"worker_key": k(r["worker"], "worker"), "pay_group": r["pay_group"], "period_end": r["period_end"],
                           "net_sign": _sign(r["net_amount"]), "gross_sign": _sign(r["gross_amount"]), "status": r["status"],
                           "on_purpose": r["on_purpose"] is True} for r in rows["pay_results"]]
    out["payroll_inputs"] = [{"period_end": r["period_end"], "approved": bool(r["approved_by"]),
                              "same_person": bool(r["approved_by"]) and k(r["entered_by"], "worker") == k(r["approved_by"], "worker")}
                             for r in rows["payroll_inputs"]]
    out["settlement_accounts"] = [{"account_key": acct(r), "payee_key": k(r["payee"], "worker"), "inactive": bool(r["inactive"]),
                                   "joint": r["joint_account_declared"] is True} for r in rows["settlement_accounts"]]
    swings = {}
    for r in sorted(rows["pay_group_totals"], key=lambda r: str(r["period_end"])):
        g = swings.setdefault(r["pay_group"], {"prev": None, "rows": []})
        if g["prev"]:
            p = g["prev"]
            g["rows"].append({"period_end": r["period_end"], "gross_change_pct": _pct(r["gross_amount"], p["gross_amount"]),
                              "net_change_pct": _pct(r["net_amount"], p["net_amount"]),
                              "headcount_change_pct": _pct(r["headcount_paid"], p["headcount_paid"])})
        g["prev"] = r
    out["pay_group_swings"] = {g: v["rows"] for g, v in sorted(swings.items())}
    out["off_cycle"] = [{"type": r["type"], "payment_date": r["payment_date"], "worker_key": k(r["worker"], "worker"),
                         "same_person": bool(r["approved_by"]) and k(r["initiated_by"], "worker") == k(r["approved_by"], "worker")}
                        for r in rows["off_cycle"]]
    out["withholding_orders"] = [{"worker_key": k(r["worker"], "worker"), "active": str(r["status"]).lower() == "active",
                                  "in_arrears": (_num(r["arrears_balance"]) or 0) > 0, "arrears_since": r["arrears_since"]}
                                 for r in rows["withholding_orders"]]
    stored_ok(out)
    return out


def stored_ok(doc, path="$"):
    """Refuse a document that holds an amount, an account number, an IBAN or a raw worker field (SEC-010)."""
    if isinstance(doc, dict):
        for key, v in doc.items():
            if FORBIDDEN_KEY.search(str(key)):
                raise Refused(f"{path}.{key} is kept out of the payroll store")
            stored_ok(v, f"{path}.{key}")
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            stored_ok(v, f"{path}[{i}]")
    elif isinstance(doc, str) and IBAN.search(doc):
        raise Refused(f"{path} looks like an IBAN")


def catalogue():
    with open(CATALOGUE, encoding="utf-8") as f:
        return {c["id"]: c for c in json.load(f)["checks"]}


def _band(n, amber_max):
    return "green" if n == 0 else "amber" if n <= amber_max else "red"


def checks(red, as_of):
    """{check id: {status, failing, population?, detail?, _keys?}} from the reduced document."""
    today = dt.date.fromisoformat(as_of)
    r = {}
    late = [p for p in red["payments"] if not p["canceled"] and _day(p["payment_date"]) and _day(p["payment_date"]) <= today
            and not (_day(p["settled_date"]) and _day(p["settled_date"]) <= _day(p["payment_date"]))]
    old = [p for p in late if (today - _day(p["payment_date"])).days > 2]
    r["HC-D-025"] = {"status": "red" if len(late) > 3 or old else _band(len(late), 3), "failing": len(late),
                     "population": len(red["payments"]), "older_than_2_days": len(old)}
    mw = [m for m in red["minimum_wage"] if m["ratio"] is not None]
    below = [m for m in mw if m["ratio"] < 1]
    thin = [m for m in mw if 1 <= m["ratio"] < 1.03]
    r["HC-D-026"] = {"status": "red" if below else "amber" if mw and len(thin) / len(mw) > 0.01 else "green",
                     "failing": len(below), "population": len(mw), "under_3pct_headroom": len(thin),
                     "_keys": [m["worker_key"] for m in below]}
    near = [e for e in red["payment_elections"] if e["days_before_pay"] is not None and 0 <= e["days_before_pay"] <= NEAR_PAY_DAYS]
    by_other = [e for e in near if not e["changed_by_self"] and not e["has_event"]]
    payees = len({e["worker_key"] for e in red["payment_elections"]}) or 1
    r["HC-D-027"] = {"status": "red" if by_other or len(near) / payees > 0.01 else "amber" if near else "green",
                     "failing": len(by_other), "near_pay_date": len(near), "self_service": len(near) - len(by_other),
                     "_keys": [e["worker_key"] for e in near]}
    last = max((p["period_end"] for p in red["pay_results"] if p["status"] == "Complete"), default=None)
    neg = [p for p in red["pay_results"] if p["period_end"] == last and p["status"] == "Complete"
           and p["net_sign"] in ("negative", "zero") and p["gross_sign"] == "positive" and not p["on_purpose"]]
    r["HC-D-028"] = {"status": _band(len(neg), 5), "failing": len(neg), "period_end": last,
                     "population": sum(1 for p in red["pay_results"] if p["period_end"] == last)}
    bad = [i for i in red["payroll_inputs"] if not i["approved"] or i["same_person"]]
    r["HC-D-029"] = {"status": _band(len(bad), 5), "failing": len(bad), "population": len(red["payroll_inputs"])}
    sa = shared_accounts.evaluate_keyed(red["settlement_accounts"])
    r["HC-D-032"] = {"status": sa["status"], "failing": sa["undeclared"], "shared": sa["shared"],
                     "_keys": [e["account_hash"] for e in sa["evidence"]]}
    worst, groups = 0.0, 0
    for rows in red["pay_group_swings"].values():
        if rows:
            groups += 1
            x = rows[-1]
            worst = max(worst, *(abs(v) for v in (x["gross_change_pct"], x["net_change_pct"]) if v is not None))
            if abs(x.get("headcount_change_pct") or 0) > 2:
                worst = max(worst, 10.1)
    r["HC-D-034"] = {"status": "green" if worst < 3 else "amber" if worst <= 10 else "red", "max_change_pct": worst,
                     "pay_groups": groups}
    paid = len({p["worker_key"] for p in red["pay_results"] if p["period_end"] == last}) or 1
    per_k = round(1000.0 * len(red["off_cycle"]) / paid, 1)
    selfpaid = [o for o in red["off_cycle"] if o["same_person"]]
    r["HC-D-035"] = {"status": "red" if per_k > 15 or selfpaid else "amber" if per_k >= 5 else "green",
                     "per_1000_paid": per_k, "failing": len(red["off_cycle"]), "self_approved": len(selfpaid)}
    arrears = [o for o in red["withholding_orders"] if o["active"] and o["in_arrears"]]
    aged = [o for o in arrears if _day(o["arrears_since"]) and (today - _day(o["arrears_since"])).days > 62]
    r["HC-D-036"] = {"status": "red" if len(arrears) > 3 or aged else _band(len(arrears), 3), "failing": len(arrears),
                     "older_than_2_periods": len(aged), "_keys": [o["worker_key"] for o in arrears]}
    return r


def native_payroll_audit(export_dir=None, rows=None, salt=None):
    """HC-D-037 through the TH-002 NativeAudit rule type: the config entry in native_audits.json, no custom code."""
    from controls import native_audit as na
    with open(os.path.join(ROOT, "assessment", "controls", "native_audits.json"), encoding="utf-8") as f:
        pack = json.load(f)
    entry = next(e for e in pack["checks"] if e["id"] == "HC-D-037")
    res = na.run_check(entry, na.catalogue()["HC-D-037"], pack, export_dir, None, rows, salt)
    return na.stored(res)


def run(reduced, store, run_id, as_of, audits=None, audit_rows=None, writer=None):
    """Every check of the pack. Person-level keys go to the restricted level; the result holds counts only."""
    if not config().get("enabled"):
        raise PackDisabled("the payroll pack is off (health/payroll_pack.json) until the SEC-010 wall passes")
    stored_ok(reduced)
    import evidence
    cat = catalogue()
    out = {}
    for cid, res in checks(reduced, as_of).items():
        keys = res.pop("_keys", [])
        c = cat[cid]
        if keys and c.get("output_level") == "restricted":
            writer = writer or evidence.EvidenceWriter(store)
            res.update(writer.person_list(run_id, cid, keys, as_of, case_for=c["remediation"]["contact_role"]))
            res["case"] = {"owner_role": c["remediation"]["contact_role"], "level": evidence.RESTRICTED_ROLE}
        out[cid] = res
    a = native_payroll_audit(audits, audit_rows)
    out["HC-D-037"] = {"status": a["status"], "counts": a.get("counts"), "rule_type": "NativeAudit",
                       **({"reason": a["reason"]} if a.get("reason") else {})}
    for cid, pack in ELSEWHERE.items():
        out[cid] = {"status": "skipped", "detail": f"runs in the {pack} pack"}
    for cid, why in NOT_RUNNABLE.items():
        out[cid] = {"status": "skipped", "detail": why}
    doc = {"run_id": run_id, "as_of": as_of, "checks": out}
    stored_ok(doc)
    return doc


def _private_dir(store, *parts):
    sys.path.insert(0, HERE)
    import capture, snapshot
    out = os.path.join(os.path.abspath(store), "payroll", *parts)
    if snapshot.in_a_repository(out) or os.path.realpath(out).startswith(os.path.realpath(capture.ROOT) + os.sep):
        raise ValueError("payroll results are tenant data: write them to the private store")
    os.makedirs(out, mode=0o700, exist_ok=True)
    return out


def write(doc, store, kind):
    stored_ok(doc)
    path = os.path.join(_private_dir(store, kind), doc.get("run_id", "run") + ".json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(fd, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Payroll pack (TH-009), behind the SEC-010 wall")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("reduce"); p.add_argument("raw"); p.add_argument("store"); p.add_argument("--run-id", required=True)
    q = sub.add_parser("run"); q.add_argument("store"); q.add_argument("--run-id", required=True)
    q.add_argument("--as-of", default=dt.date.today().isoformat()); q.add_argument("--audits")
    a = ap.parse_args(argv)
    import evidence
    if a.cmd == "reduce":
        raw = {}
        for s in INPUTS:
            f = os.path.join(a.raw, s + ".json")
            if os.path.exists(f):
                with open(f, encoding="utf-8") as fh:
                    raw[s] = json.load(fh)
        red = reduce(raw, evidence.EvidenceWriter(a.store))
        red["run_id"] = a.run_id
        print(write(red, a.store, "reduced"))
        return 0
    with open(os.path.join(a.store, "payroll", "reduced", a.run_id + ".json"), encoding="utf-8") as f:
        red = json.load(f)
    print(write(run(red, a.store, a.run_id, a.as_of, a.audits), a.store, "results"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
