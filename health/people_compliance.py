#!/usr/bin/env python3
"""A thin HR compliance slice, so the score has an honest people pillar (TH-019). Stdlib only, offline.

    python3 health/people_compliance.py run <store> [--as-of D] [--run-id R]

Five checks that need neither pay data nor the ASM-018 pay transparency dataset (their declared sources and fields
are in SLICE, and a test holds them to that): right-to-work evidence missing (HC-D-014), work authorisation expired
(HC-D-015), data subject requests overdue (HC-D-016), leavers past retention (HC-D-017) and contract or employment
end dates passed (HC-D-022). Leavers with live access (HC-C-001, the access pack, TH-005) is reported beside them.

- Each check reads a capture store (a connector pull imported by `extract.py`, or a capture) through the same
  offline replay as every pack (`capture.bulk_call`), so there is no second rule engine and no tenant call.
- Results are counts by country (or, for requests, the country field the tenant names) and a status. A source that
  holds no country gives one group, "not recorded". Nothing names a worker.
- A person-level check (catalogue output_level "restricted", TH-021) that finds people opens one case for the role
  its catalogue remediation names, at the restricted level, through the TH-017 evidence writer: worker ids are
  re-keyed with the tenant salt and written under <store>/restricted/<run>/, and the result keeps only
  evidence_count and evidence_sha256.
- Where a tenant's own names are needed (the work authorisation expiry field, the data subject request source and
  its fields) the check says {{tenant:<key>}} and the store's tenant_settings.json fills it (TH-034); a check whose
  setting is missing is skipped, never guessed.
- `assessed(results)` is the line shown next to the score: "people compliance: not assessed" unless all five ran.
  A run without them is scored under the TH-001 not-tested rule; HC-D-014 is severity 5, so its absence caps the band.
Writes <store>/people_compliance/<run>.json (counts only). Refused inside a repository (tenant data, SEC-003).
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import capture  # noqa: E402
import runner  # noqa: E402
import snapshot  # noqa: E402

COUNTRY = "workAddress_Country"
# check id -> where it reads, what fails, how it is grouped and when it is red. No field here holds pay or bank data.
SLICE = {
    "HC-D-014": {"source": "allActiveEmployees", "group": COUNTRY,
                 "fields": ["workAddress_Country", "hasFormI_9", "hireDate"],
                 "where": 'workAddress_Country = "United States of America" AND hasFormI_9 = false AND hireDate < "{{as_of-3d}}"',
                 "notes": "US employees past the 3-business-day Form I-9 window (as the people pack); local equivalents need a tenant field."},
    "HC-D-015": {"source": "allActiveEmployees", "group": COUNTRY,
                 "fields": ["workAddress_Country", "{{tenant:rtw_expiry_field}}"],
                 "where": '{{tenant:rtw_expiry_field}} < "{{as_of}}"',
                 "notes": "Expired only (red). The expiry field is the tenant's own (a custom or government id date)."},
    "HC-D-016": {"source": "{{tenant:dsr_source}}", "group": "{{tenant:dsr_country_field}}",
                 "fields": ["{{tenant:dsr_country_field}}", "{{tenant:dsr_due_field}}", "{{tenant:dsr_open_field}}"],
                 "where": '{{tenant:dsr_open_field}} = true AND {{tenant:dsr_due_field}} < "{{as_of-60d}}"',
                 "notes": "Open requests more than 60 days past their due date (the catalogue's red)."},
    "HC-D-017": {"source": "allTerminatedEmployees", "group": COUNTRY,
                 "fields": ["workAddress_Country", "terminationDate1"],
                 "where": 'terminationDate1 < "{{as_of-2920d}}"',
                 "notes": "Kept more than a year past a 7-year retention period (the area pack's rule)."},
    "HC-D-022": {"source": "allActiveEmployees", "group": COUNTRY,
                 "fields": ["workAddress_Country", "contractEndDate", "endEmploymentDate"],
                 "where": 'contractEndDate < "{{as_of-30d}}" OR endEmploymentDate < "{{as_of-30d}}"',
                 "notes": "Still active more than 30 days after the end date (red). Probation outcomes are not a worker field."},
}
BESIDE = "HC-C-001"
NOT_GROUPED = "not recorded"


def catalogue():
    return {c["id"]: c for c in snapshot.catalogue_doc()["checks"]}


def assessed(results):
    """The line next to the score: assessed only when every check of the slice has a status."""
    ok = all((results.get(c) or {}).get("status") in ("green", "amber", "red") for c in SLICE)
    return "people compliance: assessed" if ok else "people compliance: not assessed"


def _query(fields, source, where):
    return {"query": f"SELECT {', '.join(['workdayID'] + fields)} FROM {source} WHERE {where}"}


def _all(call, args):
    """Every row of a bulk answer (paging as the live tool does), or None when nothing in the store answers it."""
    out, a = [], dict(args, limit=500)
    while True:
        page = call("tenant_wql_query", a)
        if page is None:
            return None
        out += page["rows"]
        if not page.get("next_cursor"):
            return page["total"], out
        a = dict(args, limit=500, cursor=page["next_cursor"])


def run_check(cid, spec, call, as_of, settings):
    try:
        spec = runner.fill_tenant(spec, settings)
    except KeyError as e:
        return {"status": "skipped", "detail": f"needs tenant setting {e.args[0]}"}
    where = runner.render({"w": spec["where"]}, as_of)["w"]
    try:
        got = _all(call, _query([spec["group"]], spec["source"], where))
        grouped = got is not None
        if not grouped:  # the store has no country for this source: count without it
            got = _all(call, _query([], spec["source"], where))
        pop = call("tenant_wql_query", {"query": f"SELECT workdayID FROM {spec['source']}", "limit": 1})
    except capture.BulkUnusable:
        return {"status": "error", "detail": "BulkUnusable"}
    if got is None:
        return {"status": "skipped", "detail": "not in the store"}
    total, rows = got
    by = {}
    for r in rows:
        g = runner._texts(r.get(spec["group"])) if grouped else []
        k = g[0] if g else NOT_GROUPED
        by[k] = by.get(k, 0) + 1
    return {"status": "red" if total else "green", "failing": total, "population": pop["total"] if pop else None,
            "by_group": dict(sorted(by.items())), "_ids": [r["workdayID"] for r in rows if r.get("workdayID")]}


def run(store, as_of, run_id, salt=None, call=None):
    """The slice for one store: {run_id, as_of, line, checks: {id: result}, beside: {HC-C-001: result}}. Person-level
    findings open cases at the restricted level; the returned document holds counts only."""
    import evidence
    cat = catalogue()
    call = call or capture.bulk_call(store)
    settings = capture.tenant_settings(store)
    w = None
    out = {}
    for cid, spec in SLICE.items():
        r = run_check(cid, spec, call, as_of, settings)
        ids = r.pop("_ids", [])
        c = cat[cid]
        if ids and c.get("output_level") == "restricted":
            w = w or evidence.EvidenceWriter(store, salt)
            keyed = [w.hash_key(x, "worker")[2:] for x in ids]
            r.update(w.person_list(run_id, cid, keyed, as_of, case_for=c["remediation"]["contact_role"]))
            r["case"] = {"owner_role": c["remediation"]["contact_role"], "level": evidence.RESTRICTED_ROLE}
        out[cid] = r
    pack = next(c for p in capture.packs() for c in p["checks"] if c["id"] == BESIDE)
    b = runner.run_check(pack, call, as_of, settings)
    beside = {BESIDE: {k: b.get(k) for k in ("status", "failing", "population")}}
    return {"run_id": run_id, "as_of": as_of, "line": assessed(out), "checks": out, "beside": beside}


def write(doc, store):
    out = os.path.join(os.path.abspath(store), "people_compliance")
    if snapshot.in_a_repository(out) or os.path.realpath(out).startswith(os.path.realpath(capture.ROOT) + os.sep):
        raise ValueError("people compliance results are tenant data: write them to the private store")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, doc["run_id"] + ".json")
    with open(path, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Thin HR compliance slice (TH-019)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("store"); p.add_argument("--as-of", default=capture.DEFAULT_AS_OF); p.add_argument("--run-id")
    a = ap.parse_args(argv)
    capture._no_network()
    doc = run(a.store, a.as_of, a.run_id or f"people-{a.as_of}")
    print(write(doc, a.store))
    print(doc["line"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
