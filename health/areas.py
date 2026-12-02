#!/usr/bin/env python3
"""Area agents (TH-033): one agent per health area reads every scored snapshot and writes that area's findings.

The catalogue (`backlog/health/checks.json`) says what to check and the packs say how. `backlog/health/areas.json`
splits the catalogue into twelve areas (security and access, business process configuration, HR data, pay, ...);
every check id is in exactly one area. For each snapshot that `capture.py score` (or the daily timeline) wrote, an
area agent:

  * scores its own checks with the same arithmetic as the tenant score (backlog/health/score.py), so an area has a
    300-850 sub-score, a band and its own coverage (an area under 60% coverage is "Not scored", like the tenant);
  * lists its findings (red first, then amber), each with the catalogue's why, risk and next step;
  * says what changed since the previous snapshot: new reds, fixed, worse, better, newly tested, no longer tested;
  * names the coverage gap: the checks in the area that did not run, ordered by how much coverage running each would
    add to the whole tenant score, with the reason each did not run.

Stdlib only. Nothing here calls the tenant: it reads snapshot files. Findings are tenant data, so `write` refuses a
folder inside a git checkout (the same rule as `snapshot.write`).

  python3 health/areas.py run <store> [--force]       # every snapshot in <store>/snapshots without findings yet
  python3 health/areas.py show <snapshot.json> [--prev <snapshot.json>] [--area AREA]   # print, write nothing
"""
import argparse, glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "backlog", "health"))
import score as scoring  # noqa: E402  (backlog/health/score.py)

AREAS_PATH = os.path.join(ROOT, "backlog", "health", "areas.json")
CATALOGUE_PATH = os.path.join(ROOT, "backlog", "health", "checks.json")
RAN = ("green", "amber", "red")
RANK = {"red": 0, "amber": 1, "green": 2}
INSIGHT = ("why_it_matters", "business_risk", "next_step")


def load_areas(path=AREAS_PATH):
    return json.load(open(path))


def load_catalogue(path=CATALOGUE_PATH):
    return json.load(open(path))


def check_areas(areas, catalogue):
    """Problems with the area split, as a list of strings (empty when it is sound): every catalogue check is in exactly
    one area, every area id is a catalogue check, area slugs and proposal prefixes are unique."""
    ids = [c["id"] for c in catalogue["checks"]]
    seen, problems = {}, []
    slugs = [a.get("area") for a in areas.get("areas", [])]
    prefixes = [a.get("proposal_prefix") for a in areas.get("areas", [])]
    if len(set(slugs)) != len(slugs):
        problems.append("area slugs are not unique")
    if len(set(prefixes)) != len(prefixes) or any(not (p or "").startswith("P-") for p in prefixes):
        problems.append("proposal prefixes must be unique and start with P-")
    for a in areas.get("areas", []):
        for cid in a.get("checks", []):
            if cid in seen:
                problems.append(f"{cid} is in both {seen[cid]} and {a['area']}")
            seen[cid] = a["area"]
            if cid not in ids:
                problems.append(f"{cid} in area {a['area']} is not in the catalogue")
    for cid in ids:
        if cid not in seen:
            problems.append(f"{cid} is in no area")
    return problems


def _coverage_weights(catalogue, config):
    """Share of the whole tenant score's coverage that each check carries (SCORE.md step 8)."""
    pw, sw = config["pillar_weights"], {int(k): v for k, v in config["severity_weights"].items()}
    checks = catalogue["checks"]
    tot = {p: sum(sw[c["severity"]] for c in checks if c["pillar"] == p) for p in pw}
    live = sum(pw[p] for p in pw if tot[p])
    return {c["id"]: pw[c["pillar"]] * sw[c["severity"]] / tot[c["pillar"]] / live for c in checks if tot[c["pillar"]]}


def _results(snap):
    """The snapshot's results whatever file shape it came in (capture.py score file, or the bare snapshot)."""
    s = snap.get("snapshot", snap)
    return s.get("run_id"), s.get("extracted_at"), s.get("as_of"), s.get("results", {})


def area_findings(area, catalogue, snap, prev=None, config=None):
    """One area agent's output for one snapshot (and the one before it, when given)."""
    config = scoring._config(config)
    by_id = {c["id"]: c for c in catalogue["checks"]}
    mine = [by_id[i] for i in area["checks"] if i in by_id]
    run_id, extracted_at, as_of, res = _results(snap)
    prev_res = _results(prev)[3] if prev else None
    out = {"area": area["area"], "title": area["title"], "run_id": run_id, "extracted_at": extracted_at,
           "as_of": as_of, "catalogue_version": catalogue.get("catalogue_version"),
           "scoring_version": config.get("scoring_version"), "checks": len(mine)}
    if not mine:
        out.update(score=None, band=scoring.NOT_SCORED, coverage=0.0, findings=[], passed=[], not_tested=[],
                   changes=None, coverage_gap=[],
                   note="No catalogue checks in this area yet: see backlog/health/proposals for researched ones.")
        return out
    sub = {"catalogue_version": catalogue.get("catalogue_version"), "checks": mine}
    sc = scoring.score(sub, {"run_id": run_id, "extracted_at": extracted_at,
                             "results": {c["id"]: res[c["id"]] for c in mine if c["id"] in res}}, config=config)
    out.update(score=sc["score"], band=sc["band"], coverage=sc["coverage"], capped_by=sc.get("capped_by", []))

    def item(c):
        r = res.get(c["id"], {})
        it = {"id": c["id"], "title": c["title"], "severity": c["severity"], "pillar": c["pillar"],
              "status": r.get("status")}
        for k in ("metric", "population", "failing"):
            if r.get(k) is not None:
                it[k] = r[k]
        return it

    ran = [c for c in mine if res.get(c["id"], {}).get("status") in RAN]
    findings = sorted((c for c in ran if res[c["id"]]["status"] != "green"),
                      key=lambda c: (RANK[res[c["id"]]["status"]], -c["severity"], c["id"]))
    out["findings"] = [dict(item(c), **{k: c[k] for k in INSIGHT if c.get(k)}) for c in findings]
    out["passed"] = sorted(c["id"] for c in ran if res[c["id"]]["status"] == "green")

    cw = _coverage_weights(catalogue, config)
    gap = [c for c in mine if c not in ran]
    out["not_tested"] = [{"id": c["id"], "severity": c["severity"],
                          "status": res.get(c["id"], {}).get("status"),
                          "reason": res.get(c["id"], {}).get("detail") or scoring.REASONS.get(
                              res.get(c["id"], {}).get("status"), scoring.REASONS[None])} for c in gap]
    out["coverage_gap"] = [{"id": c["id"], "title": c["title"], "severity": c["severity"],
                            "adds_tenant_coverage": round(cw.get(c["id"], 0.0), 4)}
                           for c in sorted(gap, key=lambda c: (-cw.get(c["id"], 0.0), c["id"]))]
    out["changes"] = None if prev_res is None else _changes(mine, prev_res, res)
    return out


def _changes(mine, before, after):
    ch = {"new_red": [], "fixed": [], "worse": [], "better": [], "newly_tested": [], "no_longer_tested": []}
    for c in mine:
        a, b = before.get(c["id"], {}).get("status"), after.get(c["id"], {}).get("status")
        if a == b:
            continue
        if a in RAN and b in RAN:
            if b == "red":
                ch["new_red"].append(c["id"])
            elif b == "green":
                ch["fixed"].append(c["id"])
            elif RANK[b] < RANK[a]:
                ch["worse"].append(c["id"])
            else:
                ch["better"].append(c["id"])
        elif b in RAN:
            ch["newly_tested"].append(c["id"])
            if b == "red":
                ch["new_red"].append(c["id"])
        elif a in RAN:
            ch["no_longer_tested"].append(c["id"])
    return ch


def run_all(areas, catalogue, snap, prev=None, config=None):
    """Every area agent on one snapshot, plus a one-table summary."""
    per = [area_findings(a, catalogue, snap, prev, config) for a in areas["areas"]]
    summary = [{"area": f["area"], "title": f["title"], "checks": f["checks"], "score": f["score"], "band": f["band"],
                "coverage": f["coverage"], "red": sum(x["status"] == "red" for x in f["findings"]),
                "amber": sum(x["status"] == "amber" for x in f["findings"]), "not_tested": len(f["not_tested"]),
                "new_red": len((f["changes"] or {}).get("new_red", []))} for f in per]
    return {"run_id": per[0]["run_id"] if per else None, "summary": summary, "areas": per}


def markdown(doc):
    L = [f"# Area findings, run {doc['run_id']}", "",
         "Private: tenant data. Written by `health/areas.py`; one agent per area of `backlog/health/areas.json`.", "",
         "| Area | Checks | Score | Band | Coverage | Red | Amber | Not tested | New red |", "|---|---|---|---|---|---|---|---|---|"]
    for s in doc["summary"]:
        L.append(f"| {s['title']} | {s['checks']} | {s['score'] if s['score'] is not None else '-'} | {s['band']} | "
                 f"{round(100 * (s['coverage'] or 0))}% | {s['red']} | {s['amber']} | {s['not_tested']} | {s['new_red']} |")
    for f in doc["areas"]:
        if not f["checks"]:
            continue
        L += ["", f"## {f['title']}", ""]
        for x in f["findings"]:
            L.append(f"- **{x['status']}** {x['id']} (sev {x['severity']}) {x['title']}"
                     + (f". Next: {x['next_step']}" if x.get("next_step") else ""))
        if f["coverage_gap"]:
            top = ", ".join(f"{g['id']} (+{round(100 * g['adds_tenant_coverage'], 1)} pts)" for g in f["coverage_gap"][:5])
            L.append(f"- Not tested, biggest coverage gain first: {top}")
    return "\n".join(L) + "\n"


def _in_repo(path):
    """True when the folder, or any folder above it after following links, holds a `.git`, or lies in this repo."""
    d = os.path.realpath(path)
    if d == os.path.realpath(ROOT) or d.startswith(os.path.realpath(ROOT) + os.sep):
        return True
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return True
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up


def write(doc, out_dir):
    if _in_repo(out_dir):
        raise ValueError(f"refusing to write area findings inside a git checkout: {out_dir}")
    os.makedirs(out_dir, exist_ok=True)
    json.dump(doc, open(os.path.join(out_dir, "areas.json"), "w"), indent=1, sort_keys=True)
    for f in doc["areas"]:
        json.dump(f, open(os.path.join(out_dir, f["area"] + ".json"), "w"), indent=1, sort_keys=True)
    open(os.path.join(out_dir, "areas.md"), "w").write(markdown(doc))


def _snapshots(store):
    """Scored snapshot files in the store, oldest first by extract time."""
    files = []
    for p in glob.glob(os.path.join(store, "snapshots", "*.json")):
        try:
            d = json.load(open(p))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("snapshot", d).get("results"), dict):
            files.append((d.get("snapshot", d).get("extracted_at") or "", p, d))
    return [(p, d) for _, p, d in sorted(files)]


def _stale(snapshot_path, out):
    """No findings yet, or the snapshot file was rewritten after them (a re-scored run keeps its run id)."""
    done = os.path.join(out, "areas.json")
    return not os.path.exists(done) or os.path.getmtime(snapshot_path) > os.path.getmtime(done)


def run_store(store, force=False, config=None):
    """Run every area agent on each snapshot of the store with no findings, or findings older than the snapshot file.
    Returns the run ids written."""
    areas, cat = load_areas(), load_catalogue()
    problems = check_areas(areas, cat)
    if problems:
        raise ValueError("areas.json does not split the catalogue: " + "; ".join(problems))
    done, prev = [], None
    for path, snap in _snapshots(store):
        run_id = _results(snap)[0] or os.path.splitext(os.path.basename(path))[0]
        out = os.path.join(store, "findings", str(run_id))
        if force or _stale(path, out):
            write(run_all(areas, cat, snap, prev, config), out)
            done.append(run_id)
        prev = snap
    return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run"); p.add_argument("store"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("show"); p.add_argument("snapshot"); p.add_argument("--prev"); p.add_argument("--area")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    if a.cmd == "check":
        problems = check_areas(load_areas(), load_catalogue())
        print("\n".join(problems) or "ok: every check is in exactly one area")
        return 1 if problems else 0
    if a.cmd == "run":
        done = run_store(a.store, a.force)
        print(f"area findings written for {len(done)} snapshot(s): {', '.join(map(str, done)) or 'none new'}")
        return 0
    doc = run_all(load_areas(), load_catalogue(), json.load(open(a.snapshot)),
                  json.load(open(a.prev)) if a.prev else None)
    if a.area:
        doc = next(f for f in doc["areas"] if f["area"] == a.area)
        print(json.dumps(doc, indent=1))
    else:
        print(markdown(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
