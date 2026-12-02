#!/usr/bin/env python3
"""TH-018 capture list: one line per catalogue check (all 87) and per migration / live-demo recording, saying whether
it was captured (file, capture time), cannot be captured from the demo tenant (why) or needs consent.

usage: capture_list.py <store> [--out-dir D]   writes capture_list.json and capture_list.md into D (default <store>)
Reads <store>/calls/*.json (live MCP recordings), <store>/bulk/*/manifest.json (Actions bulk runs) and
capture/reasons.json (why a check has no capture). Holds counts and file names only, no tenant rows.
"""
import argparse, glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "health"))
import capture  # noqa: E402

STATUSES = ("captured", "cannot be captured from the demo tenant", "needs consent")


def pack_calls(store, as_of):
    """check id -> what the replay read for it (recorded calls, or bulk reads of the same source) and what it missed."""
    out = {}
    settings = capture.tenant_settings(store)
    for pk in capture.packs():
        for chk in pk["checks"]:
            used, missing = [], {}
            res = capture.runner.run_check(chk, capture.store_call(store, missing, used), as_of, settings)
            # a replay that errored (a bulk part that cannot be trusted, a truncated read) did not capture the check
            out[chk["id"]] = {"pack": pk["pack"], "used": used, "missing": sorted(missing), "ran": res["status"] in ("green", "amber", "red")}
    return out


def bulk_items(store):
    items = {}
    for m in sorted(glob.glob(os.path.join(store, "bulk", "*", "manifest.json"))):
        run = os.path.basename(os.path.dirname(m))
        for it in json.load(open(m))["items"]:
            if it["status"] == "ok" and not it.get("parts"):  # every field failed (needed a prompt or filter): nothing was read
                it = dict(it, status="no data", error="every field needed a prompt or filter, so no rows were read")
            prev = items.get(it["name"])
            if prev is None or (it["status"] == "ok" and prev["status"] != "ok") or ((it["status"] == "ok") == (prev["status"] == "ok")
                                                                                        and (len(run), run) > (len(prev["run"]), prev["run"])):
                items[it["name"]] = dict(it, run=run)
    return items


def build(store, as_of=capture.DEFAULT_AS_OF):
    reasons = json.load(open(os.path.join(HERE, "reasons.json")))
    calls = {r["key"]: r for r in capture.records(store)}
    packs = pack_calls(store, as_of)
    bulk = bulk_items(store)
    checks = []
    for c in capture.catalogue():
        row = {"id": c["id"], "title": c["title"], "pillar": c["pillar"], "severity": c["severity"], "query_type": c["query"]["type"]}
        p = packs.get(c["id"])
        r = reasons["checks"].get(c["id"], {})
        if p and p["ran"] and not p["missing"] and p["used"]:
            row.update(status="captured", pack=p["pack"], files=[u["file"] for u in p["used"]],
                       captured_at=max(u["captured_at"] for u in p["used"]), rows=sum(u["rows"] for u in p["used"]))
        elif any(b in bulk and bulk[b]["status"] == "ok" for b in r.get("raw", [])):
            row.update(status="captured", reason="raw source only: no pack query yet, so the replay scores it skipped")
            if p:
                row["pack"] = p["pack"]
        else:
            why = r.get("why") or ("pack query not recorded yet" if p else "no runnable query in any pack")
            failed = [f"{b}: {bulk[b].get('error') or bulk[b]['status']}" for b in r.get("raw", []) if b in bulk]
            row.update(status=r.get("status", "cannot be captured from the demo tenant"),
                       reason=why + ("; raw source tried, " + "; ".join(failed) if failed else ""))
            if p:
                row["pack"] = p["pack"]
        raw = [b for b in r.get("raw", []) if b in bulk and bulk[b]["status"] == "ok"]
        if raw:
            row["raw_sources"] = [{"name": b, "run": bulk[b]["run"], "captured_at": bulk[b]["captured_at"],
                                   "rows": max([x["row_count"] for x in bulk[b]["parts"]], default=0)} for b in raw]
        assert row["status"] in STATUSES, row
        checks.append(row)
    consumers = []
    for name, spec in reasons["consumers"].items():
        for need in spec["needs"]:
            b = bulk.get(need["bulk"]) if "bulk" in need else None
            consumers.append({"consumer": name, "need": need["what"], "source": need.get("bulk") or need.get("file"),
                              "exists": bool(b and b["status"] == "ok") or bool(need.get("file") and os.path.exists(os.path.join(store, "..", "..", need["file"]))),
                              "rows": max([x["row_count"] for x in b["parts"]], default=0) if b and b["status"] == "ok" else None,
                              "captured_at": b["captured_at"] if b and b["status"] == "ok" else None,
                              "error": b.get("error") if b and b["status"] != "ok" else None})
    return {"as_of": as_of, "store": "private project files: tenant-captures/2026-12-01 (never the repo or the public site)",
            "checks": checks, "consumers": consumers,
            "bulk": {k: {"status": v["status"], "run": v["run"], "error": v.get("error"),
                         "rows": max([x["row_count"] for x in v.get("parts", [])], default=0)} for k, v in sorted(bulk.items())},
            "live_calls": len(calls)}


def markdown(cl):
    from collections import Counter
    n = Counter(c["status"] for c in cl["checks"])
    out = [f"# Demo tenant capture list (TH-018), as of {cl['as_of']}", "",
           f"Store: {cl['store']}. {len(cl['checks'])} checks: " + ", ".join(f"{v} {k}" for k, v in n.items()) +
           f". {cl['live_calls']} live MCP calls recorded.", "", "## Health checks", "",
           "| Check | Sev | Status | Where / why |", "|---|---|---|---|"]
    for c in cl["checks"]:
        where = c.get("reason", "") if "files" not in c else (f"{c['pack']} pack, {len(c['files'])} call(s), {c['rows']} rows, {c['captured_at']}" if c["status"] == "captured"
                 else c["reason"])
        if c.get("raw_sources"):
            where += "; raw: " + ", ".join(f"{r['name']} ({r['rows']} rows)" for r in c["raw_sources"])
        out.append(f"| {c['id']} {c['title']} | {c['severity']} | {c['status']} | {where} |")
    out += ["", "## Migration pipeline and live tenant demo", "", "| Consumer | Needs | Recording | Exists | Rows |", "|---|---|---|---|---|"]
    for c in cl["consumers"]:
        out.append(f"| {c['consumer']} | {c['need']} | {c['source']} | {'yes' if c['exists'] else 'no' + (' (' + c['error'][:80] + ')' if c.get('error') else '')} | {c['rows'] if c['rows'] is not None else ''} |")
    out += ["", "## Bulk sources", "", "| Source | Status | Rows |", "|---|---|---|"]
    for k, v in cl["bulk"].items():
        out.append(f"| {k} | {v['status']}{' ' + v['error'][:80] if v.get('error') else ''} | {v['rows']} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("store"); ap.add_argument("--out-dir")
    a = ap.parse_args()
    cl = build(a.store)
    d = a.out_dir or a.store
    json.dump(cl, open(os.path.join(d, "capture_list.json"), "w"), indent=1)
    open(os.path.join(d, "capture_list.md"), "w").write(markdown(cl))
    print(json.dumps({k: v for k, v in __import__("collections").Counter(c["status"] for c in cl["checks"]).items()}))
