#!/usr/bin/env python3
"""Synthetic tenant history for tests and the design mockup (TH-024). Invented values only, never tenant data.

usage: python3 timeline/tl_synthetic.py <store> [--days 7]
Writes bulk-style output for each day, reduces it with tl.reduce, places it under <store>/daily/snapshots,
then runs tl.diff_store, so the store looks like a week of real daily runs.
"""
import argparse, datetime as dt, gzip, hashlib, json, random, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tl  # noqa: E402

TEMPLATE = {"items": [
    {"name": "all_security_groups", "domain": "security", "mode": "full"},
    {"name": "domain_security_policies", "domain": "security", "mode": "full"},
    {"name": "business_process_definitions", "domain": "business_process", "mode": "full"},
    {"name": "all_integration_systems_audited", "domain": "integration", "mode": "full"},
    {"name": "agent_registrations", "domain": "agents", "mode": "full", "volatile": ["(?i)lastactivation"]},
    {"name": "sign_ons", "domain": "activity", "mode": "events"},
    {"name": "cost_centers", "domain": "finance_setup", "mode": "full"},
    {"name": "all_active_employees", "domain": "people", "mode": "hashed", "keep": ["(?i)location|costcenter"]},
]}


def ref(d, i):
    return {"descriptor": d, "id": hashlib.md5(f"{d}{i}".encode()).hexdigest()[:12]}


def day_rows(day: int, rnd: random.Random) -> dict:
    groups = [{"workdayID": f"sg{i}", "securityGroup": ref(f"Example Group {i}", i), "inactive": False,
               "members": 10 + i + (day if i == 3 else 0)} for i in range(12 + (1 if day >= 4 else 0))]
    # planted policy change (TH-027): from day 3 Example Domain 2 grants view to Example Group 3 and drops Example Group 0
    pols = [{"workdayID": f"dp{i}", "domain": ref(f"Example Domain {i}", i),
             "view_OnlySecurityGroups": [ref(f"Example Group {j}", j) for j in range(i % 4 + 1 + (1 if (i == 2 and day >= 3) else 0))
                                         if not (i == 2 and day >= 3 and j == 0)],
             "modifySecurityGroups": [ref(f"Example Group {10 + i % 2}", 10 + i % 2)]}
            for i in range(20)]
    bps = [{"workdayID": f"bp{i}", "businessProcessDefinition": ref(f"Example Process {i}", i),
            "steps": 4 + (1 if (i == 5 and day >= 5) else 0)} for i in range(15)]
    ints = [{"workdayID": f"is{i}", "integrationSystem": ref(f"Example Integration {i}", i), "enabled": not (i == 1 and day >= 6)}
            for i in range(6)]
    agents = [{"workdayID": f"ag{i}", "agent": ref(f"Example Agent {i}", i), "agentActive": True,
               "lastActivationDate": f"2026-12-0{day + 1}"} for i in range(2 + (1 if day >= 2 else 0))]
    signons = [{"workdayID": f"so{day}-{k}", "sign_OnTime": f"2026-12-0{day + 1}T0{k % 9}:00:00Z",
                "systemAccount1": ref(f"example.user{k % 5}", k), "authenticationType": ref("OAuth 2.0" if k % 3 else "SAML", k % 3)}
               for k in range(20 + rnd.randint(0, 15))]
    ccs = [{"workdayID": f"cc{i}", "costCenter": ref(f"Example Cost Center {i}", i), "inactive": i == 7 and day >= 1}
           for i in range(25)]
    people = [{"workdayID": f"w{i}", "legalName": f"Person {i}", "location": ref(f"Example Site {i % 3}", i % 3),
               "costCenter": ref(f"Example Cost Center {i % 25}", i % 25), "businessTitle": f"Title {i + (day if i == 4 else 0)}"}
              for i in range(40 + day)]
    return {"all_security_groups": groups, "domain_security_policies": pols, "business_process_definitions": bps,
            "all_integration_systems_audited": ints, "agent_registrations": agents, "sign_ons": signons,
            "cost_centers": ccs, "all_active_employees": people}


def write_bulk(rows: dict, out: Path, fields_extra: dict | None = None):
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for name, rs in rows.items():
        blob = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rs).encode()
        with open(out / f"{name}.0.jsonl.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as g:
            g.write(blob)
        fields = sorted({k for r in rs for k in r} | set((fields_extra or {}).get(name, [])))
        (out / f"{name}.fields.json").write_text(json.dumps([{"alias": f} for f in fields]))
        items.append({"name": name, "status": "ok", "captured_at": "x",
                      "parts": [{"file": f"{name}.0.jsonl.gz", "row_count": len(rs), "sha256": hashlib.sha256(blob).hexdigest()}]})
    (out / "manifest.json").write_text(json.dumps({"calls": 1, "read_only": "token + GET only", "items": items}))


def build(store: Path, days: int = 7, start: str = "2026-11-26T05:17:00Z") -> dict:
    rnd = random.Random(7)
    t0 = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
    for d in range(days):
        t = t0 + dt.timedelta(days=d)
        with tempfile.TemporaryDirectory() as tmp:
            bulk = Path(tmp) / "raw"
            write_bulk(day_rows(d, rnd), bulk, {"cost_centers": ["newReleaseField"]} if d >= 5 else None)
            snap = store / "daily" / "snapshots" / (t.strftime("%Y%m%dT%H%M") + f"_run{1000 + d}")
            m = tl.reduce(tl.prepare(TEMPLATE, t), bulk, snap)
            m["captured_at"] = tl.iso(t)
            (snap / "manifest.json").write_text(json.dumps(m, indent=1))
    return tl.diff_store(store)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("store"); ap.add_argument("--days", type=int, default=7)
    a = ap.parse_args()
    t = build(Path(a.store), a.days)
    print(f"{len(t['snapshots'])} snapshots, {len(t['pairs'])} pairs")
