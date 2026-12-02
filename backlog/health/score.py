#!/usr/bin/env python3
"""Tenant Health Score: a credit-score style number (300-850) per extract, with pillar scores,
coverage, hard caps, a 'not tested' list, a per-framework table and an explanation of what moved it.
Stdlib only. Design: backlog/health/SCORE.md. JS twin: health/score.mjs (same numbers, same fixtures).

Every weight, cap and threshold comes from one versioned config file, health/scoring.json (its
scoring_version is stamped on every score). Nothing here reads a clock or writes a file.

Inputs (plain dicts, so a run can be stored as JSON and rescored later):
  catalogue: {"catalogue_version", "checks": [...]} or the bare list of checks; each check has
             {"id", "pillar", "severity": 1-5} and optionally "frameworks" (list) and "domain"
  snapshot:  {"run_id", "extracted_at", "results": {check_id: {"status": green|amber|red|error|skipped,
             "detail": optional reason}}}
  history:   earlier snapshots, oldest first (used for repeat-finding weight and deltas)
  config:    the parsed scoring.json; None loads health/scoring.json

Run records (file/JSON based; the hash-chained ledger is TH-011):
  run_record(catalogue, snapshot, parameter_set) -> record carrying catalogue_version, scoring_version,
             the parameter set, the stored results and the score, restated=False
  restate(record, catalogue, parameter_set=None) -> a NEW record marked restated=True; the original is not changed
  explain_runs(catalogue, prev_record, cur_record) -> what moved; refuses (NotComparable) when the two records
             differ in parameter set, catalogue version or scoring version, until one is restated
"""
import copy, json, math, os, re, sys

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "health", "scoring.json")
STATUS_CREDIT_KEYS = ("green", "amber", "red")
NOT_TESTED = ("error", "skipped")                          # ran nothing: earns nothing, lowers coverage
VALID_STATUS = set(STATUS_CREDIT_KEYS) | set(NOT_TESTED)
DISCLAIMER = "This score is a diagnostic of the checks that ran. It is not an audit opinion."
NOT_SCORED = "Not scored"
REASONS = {"skipped": "skipped: no consent or no data source", "error": "error: the query failed",
           None: "no result in this run"}
CURRENCY_RE = re.compile(r"[A-Z]{3}")
SET_AT_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?(Z|[+-][0-9]{2}:[0-9]{2})?)?")


class NotComparable(ValueError):
    """Two run records differ in parameter set, catalogue version or scoring version: restate one first."""


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def check_config(cfg):
    """Raise ValueError when the config is not usable; returns it unchanged otherwise."""
    def need(ok, what):
        if not ok:
            raise ValueError(f"scoring config: {what}")
    need(isinstance(cfg, dict), "must be an object")
    need(_text(cfg.get("scoring_version")), "scoring_version must be a non-empty string")
    sc = cfg.get("scale")
    need(isinstance(sc, dict) and _num(sc.get("floor")) and _num(sc.get("ceil")) and sc["floor"] < sc["ceil"], "scale needs floor < ceil")
    for key in ("pillar_weights", "severity_weights"):
        w = cfg.get(key)
        need(isinstance(w, dict) and len(w) > 0 and all(_num(v) and v > 0 for v in w.values()), f"{key} must be positive numbers")
    cr = cfg.get("status_credit")
    need(isinstance(cr, dict) and sorted(cr) == sorted(STATUS_CREDIT_KEYS) and all(_num(v) and 0 <= v <= 1 for v in cr.values()),
         "status_credit needs green, amber and red between 0 and 1")
    rp = cfg.get("repeat")
    need(isinstance(rp, dict) and _int(rp.get("after")) and rp["after"] >= 1 and _num(rp.get("multiplier")) and rp["multiplier"] >= 1,
         "repeat needs after >= 1 and multiplier >= 1")
    need(_num(cfg.get("min_coverage")) and 0 <= cfg["min_coverage"] <= 1, "min_coverage must be between 0 and 1")
    caps = cfg.get("caps")
    need(isinstance(caps, dict) and _int(caps.get("severity")), "caps.severity must be an integer")
    for key in ("red", "not_tested"):
        rules = caps.get(key)
        need(isinstance(rules, list) and all(isinstance(r, dict) and _int(r.get("at_least")) and r["at_least"] >= 1 and _num(r.get("cap"))
                                             for r in rules), f"caps.{key} must be a list of {{at_least, cap}}")
    bands = cfg.get("bands")
    need(isinstance(bands, list) and len(bands) > 0 and all(isinstance(b, dict) and _num(b.get("min")) and _text(b.get("name")) for b in bands),
         "bands must be a list of {min, name}")
    need(min(b["min"] for b in bands) <= sc["floor"], "the lowest band must start at or below the floor")
    fams = cfg.get("framework_families")
    need(isinstance(fams, list) and all(isinstance(f, dict) and _text(f.get("name")) and isinstance(f.get("prefixes"), list)
                                        and all(_text(p) for p in f["prefixes"]) for f in fams),
         "framework_families must be a list of {name, prefixes}")
    need(_text(cfg.get("other_frameworks")), "other_frameworks must be a non-empty string")
    nr = cfg.get("not_run")
    need(isinstance(nr, dict) and _text(nr.get("title")) and isinstance(nr.get("groups"), list)
         and all(isinstance(g, dict) and _text(g.get("label")) and isinstance(g.get("domains"), list) for g in nr["groups"]),
         "not_run needs a title and groups of {label, domains}")
    return cfg


def load_config(path=None):
    with open(path or CONFIG_PATH, encoding="utf-8") as f:
        return check_config(json.load(f))


_default = None


def _config(config):
    global _default
    if config is not None:
        return check_config(config)
    if _default is None:
        _default = load_config()
    return _default


def _catalogue(catalogue):
    """(catalogue_version or None, checks) from {"catalogue_version", "checks"} or a bare list of checks."""
    if isinstance(catalogue, dict):
        return catalogue.get("catalogue_version"), catalogue["checks"]
    return None, catalogue


def band(score, config=None):
    cfg = _config(config)
    return next(b["name"] for b in sorted(cfg["bands"], key=lambda b: -b["min"]) if score >= b["min"])


def _status(snapshot, check_id, default):
    r = snapshot["results"].get(check_id)
    return r.get("status", default) if isinstance(r, dict) else default


def red_streak(check_id, snapshot, history):
    n = 0
    for snap in [snapshot] + list(reversed(history)):
        if _status(snap, check_id, None) == "red":
            n += 1
        else:
            break
    return n


def _cap(rules, n, ceil):
    return min([r["cap"] for r in rules if n >= r["at_least"]] + [ceil])


def score(catalogue, snapshot, history=(), config=None):
    cfg = _config(config)
    catalogue_version, catalogue = _catalogue(catalogue)
    history = list(history or ())
    floor, ceil = cfg["scale"]["floor"], cfg["scale"]["ceil"]
    pillar_weights, severity_weights, credit = cfg["pillar_weights"], cfg["severity_weights"], cfg["status_credit"]
    for c in catalogue:
        sev = c["severity"]
        if c["pillar"] not in pillar_weights or not _int(sev) or str(sev) not in severity_weights:
            raise ValueError(f"check {c['id']}: unknown pillar {c['pillar']!r} or severity {sev!r}")
    for cid, r in snapshot["results"].items():
        if not isinstance(r, dict) or r.get("status") not in VALID_STATUS:
            raise ValueError(f"check {cid}: unknown status")
    checks = {c["id"]: c for c in catalogue}
    pillars, lost = {}, {}
    for p in pillar_weights:
        rows = [c for c in catalogue if c["pillar"] == p]
        total_w = earned = scored_w = 0.0
        weights = {}
        for c in rows:
            w = severity_weights[str(c["severity"])]
            st = _status(snapshot, c["id"], "skipped")
            if st == "red" and red_streak(c["id"], snapshot, history) >= cfg["repeat"]["after"]:
                w *= cfg["repeat"]["multiplier"]
            total_w += w
            if st in credit:
                scored_w += w
                earned += w * credit[st]
                weights[c["id"]] = (w, credit[st])
        health = earned / scored_w if scored_w else None
        pillars[p] = {"health": health, "coverage": scored_w / total_w if total_w else 0.0,
                      "checks": len(rows), "scored": len(weights)}
        for cid, (w, cr) in weights.items():
            lost[cid] = (p, w * (1 - cr) / scored_w)
    live = {p: v for p, v in pillars.items() if v["health"] is not None}
    pw = sum(pillar_weights[p] for p in live)
    health = sum(pillar_weights[p] * v["health"] for p, v in live.items()) / pw if pw else 0.0
    # points each check lost versus a perfect pass, on the score scale, using the same re-weighting as health
    contrib = {cid: -(ceil - floor) * pillar_weights[p] * share / pw for cid, (p, share) in lost.items()}
    present = sum(pillar_weights[p] for p, v in pillars.items() if v["checks"])
    coverage = sum(pillar_weights[p] * v["coverage"] for p, v in pillars.items()) / present if present else 0.0
    scored = coverage >= cfg["min_coverage"]
    raw = round(floor + (ceil - floor) * health)

    # caps: an open top-severity red, and a top-severity check that was not tested, both stop the score looking good
    top = cfg["caps"]["severity"]
    top_ids = sorted(cid for cid, c in checks.items() if c["severity"] == top)
    top_red = [cid for cid in top_ids if _status(snapshot, cid, None) == "red"]
    top_untested = [cid for cid in top_ids if _status(snapshot, cid, "skipped") in NOT_TESTED]
    red_cap = _cap(cfg["caps"]["red"], len(top_red), ceil)
    untested_cap = _cap(cfg["caps"]["not_tested"], len(top_untested), ceil)
    cap = min(red_cap, untested_cap)
    final = min(raw, cap)

    not_tested = []
    for cid in sorted(checks, key=lambda i: (-checks[i]["severity"], i)):
        r = snapshot["results"].get(cid)
        st = r["status"] if r is not None else None
        if st in credit:
            continue
        reason = REASONS[st]
        if r is not None and _text(r.get("detail")):
            reason += f" ({r['detail']})"
        not_tested.append({"check": cid, "pillar": checks[cid]["pillar"], "severity": checks[cid]["severity"],
                           "status": st or "skipped", "reason": reason,
                           "caps": checks[cid]["severity"] == top and untested_cap < ceil})

    for p, v in pillars.items():
        v["score"] = None if v["health"] is None or not scored else round(floor + (ceil - floor) * v["health"])
    return {"run_id": snapshot.get("run_id"), "extracted_at": snapshot.get("extracted_at"),
            "catalogue_version": catalogue_version, "scoring_version": cfg["scoring_version"],
            "score": final if scored else None, "uncapped": raw if scored else None,
            "cap": cap if cap < ceil else None,
            "capped_by": top_red if red_cap < ceil else [],
            "not_tested_cap_by": top_untested if untested_cap < ceil else [],
            "band": band(final, cfg) if scored else NOT_SCORED,
            "coverage": round(coverage, 3), "pillars": pillars,
            "reason_codes": [cid for cid, v in sorted(contrib.items(), key=lambda kv: (kv[1], kv[0])) if v < 0][:4],
            "contributions": {k: round(v, 2) for k, v in contrib.items()},
            "not_tested": not_tested, "frameworks": _frameworks(cfg, catalogue, snapshot),
            "not_run": _not_run(cfg, catalogue, snapshot), "disclaimer": DISCLAIMER}


def _frameworks(cfg, catalogue, snapshot):
    """Per framework family: checks mapped to it, tested (green, amber or red), passed, amber, failed, not tested."""
    names = [f["name"] for f in cfg["framework_families"]] + [cfg["other_frameworks"]]
    rows = {n: {"framework": n, "checks": 0, "tested": 0, "passed": 0, "amber": 0, "failed": 0, "not_tested": 0} for n in names}
    for c in catalogue:
        hit = set()
        for fw in c.get("frameworks") or []:
            fams = [f["name"] for f in cfg["framework_families"] if any(str(fw).startswith(p) for p in f["prefixes"])]
            hit.update(fams or [cfg["other_frameworks"]])
        st = _status(snapshot, c["id"], "skipped")
        for n in hit:
            row = rows[n]
            row["checks"] += 1
            if st in NOT_TESTED:
                row["not_tested"] += 1
            else:
                row["tested"] += 1
                row[{"green": "passed", "amber": "amber", "red": "failed"}[st]] += 1
    return [rows[n] for n in names if rows[n]["checks"]]


def _not_run(cfg, catalogue, snapshot):
    """The people and payroll checks that were not run, as groups and as one line of text."""
    groups = []
    for g in cfg["not_run"]["groups"]:
        ids = sorted(c["id"] for c in catalogue if c.get("domain") in g["domains"]
                     and _status(snapshot, c["id"], "skipped") in NOT_TESTED)
        groups.append({"label": g["label"], "checks": ids})
    parts = [f"{g['label']}: {', '.join(g['checks'])}" for g in groups if g["checks"]]
    return {"groups": groups, "line": f"{cfg['not_run']['title']}: {'; '.join(parts) if parts else 'none'}."}


def explain(catalogue, prev_snap, cur_snap, history=(), config=None):
    """What moved the score between two extracts. Both are scored with the SAME catalogue and scoring
    version (re-score the earlier run if the catalogue changed), so the movement is like for like."""
    history = list(history or ())
    a = score(catalogue, prev_snap, history, config)
    b = score(catalogue, cur_snap, history + [prev_snap], config)
    moves = []
    for cid in sorted(set(a["contributions"]) | set(b["contributions"])):
        d = b["contributions"].get(cid, 0) - a["contributions"].get(cid, 0)
        sa = _status(prev_snap, cid, "skipped")
        sb = _status(cur_snap, cid, "skipped")
        if abs(d) >= 0.5 or sa != sb:
            moves.append({"check": cid, "from": sa, "to": sb, "points": round(d, 1) + 0.0})
    moves.sort(key=lambda m: -abs(m["points"]))
    notes = []
    if a["cap"] != b["cap"]:
        note = f"cap changed from {a['cap'] or 'none'} to {b['cap'] or 'none'}"
        for key, gone, came in (("capped_by", "no longer red", "turned red"),
                                ("not_tested_cap_by", "now tested", "not tested")):
            cleared = sorted(set(a[key]) - set(b[key]))
            new = sorted(set(b[key]) - set(a[key]))
            if cleared:
                note += f"; lifted because {', '.join(cleared)} {gone}"
            if new:
                note += f"; set because {', '.join(new)} {came}"
        notes.append(note)
    if abs(a["coverage"] - b["coverage"]) >= 0.05:
        notes.append(f"coverage moved from {a['coverage']:.0%} to {b['coverage']:.0%}, which changes how much the "
                     "remaining checks weigh")
    sa, sb = a["score"], b["score"]
    return {"from": sa, "to": sb, "delta": None if sa is None or sb is None else sb - sa,
            "uncapped_delta": None if sa is None or sb is None else b["uncapped"] - a["uncapped"], "moves": moves, "notes": notes}


# ---- parameter sets, run records and restatement -------------------------------------------------------------

PER_COMPANY_MAX = 200
COMPANY_KEY_MAX = 64


def check_parameter_set(p):
    """The parameter set a run used: {"materiality": {"overall", "per_company": {company: amount}}, "currency",
    "set_by", "set_at"}. Returns a clean copy; ValueError when malformed."""
    def bad(what):
        raise ValueError(f"parameter set: {what}")
    if not isinstance(p, dict):
        bad("must be an object")
    m = p.get("materiality")
    if not isinstance(m, dict) or not _num(m.get("overall")) or m["overall"] < 0:
        bad("materiality.overall must be a number >= 0")
    per = m.get("per_company", {})
    if not isinstance(per, dict) or not all(_text(k) and _num(v) and v >= 0 for k, v in per.items()):
        bad("materiality.per_company must map company to a number >= 0")
    if len(per) > PER_COMPANY_MAX or any(len(k) > COMPANY_KEY_MAX for k in per):
        bad(f"materiality.per_company allows at most {PER_COMPANY_MAX} companies with names up to {COMPANY_KEY_MAX} characters")
    if not isinstance(p.get("currency"), str) or not CURRENCY_RE.fullmatch(p["currency"]):
        bad("currency must be a three-letter code")
    if not _text(p.get("set_by")) or len(p["set_by"]) > 120:
        bad("set_by must say who set it")
    if not isinstance(p.get("set_at"), str) or not SET_AT_RE.fullmatch(p["set_at"]):
        bad("set_at must be an ISO date or date-time")
    return {"materiality": {"overall": m["overall"], "per_company": {k: per[k] for k in sorted(per)}},
            "currency": p["currency"], "set_by": p["set_by"], "set_at": p["set_at"]}


def same_parameter_set(a, b):
    """True when two parameter sets give comparable runs: same materiality (overall and per company) and currency.
    Who set it and when do not change the numbers. Two missing sets are the same; one missing is not."""
    if a is None or b is None:
        return a is None and b is None
    return a["materiality"] == b["materiality"] and a["currency"] == b["currency"]


def run_record(catalogue, snapshot, parameter_set, history=(), config=None):
    """One stored run: versions, parameter set, the results as stored and their score."""
    version, _ = _catalogue(catalogue)
    if not _text(version):
        raise ValueError("run record: the catalogue must carry catalogue_version")
    params = check_parameter_set(parameter_set)
    s = score(catalogue, snapshot, history, config)
    return {"run_id": snapshot.get("run_id"), "extracted_at": snapshot.get("extracted_at"),
            "catalogue_version": version, "scoring_version": s["scoring_version"], "parameter_set": params,
            "restated": False, "restates": None, "restated_at": None,
            "results": copy.deepcopy(snapshot["results"]), "score": s}


def restate(record, catalogue, parameter_set=None, history=(), config=None, restated_at=None):
    """Re-score a stored run from its stored results under another catalogue, scoring config or parameter set.
    Returns a new record marked restated; `record` is not changed. The caller stores both rows."""
    snapshot = {"run_id": record.get("run_id"), "extracted_at": record.get("extracted_at"), "results": record["results"]}
    new = run_record(catalogue, snapshot, record["parameter_set"] if parameter_set is None else parameter_set, history, config)
    new["restated"] = True
    new["restates"] = {"catalogue_version": record["catalogue_version"], "scoring_version": record["scoring_version"],
                       "parameter_set": copy.deepcopy(record["parameter_set"])}
    new["restated_at"] = restated_at
    return new


def explain_runs(catalogue, prev_record, cur_record, history=(), config=None):
    """explain() for two run records. Refuses to compare runs that are not like for like."""
    cfg = _config(config)
    if not same_parameter_set(prev_record.get("parameter_set"), cur_record.get("parameter_set")):
        raise NotComparable("the two runs used different parameter sets: restate one under the other's parameter set first")
    version, _ = _catalogue(catalogue)
    for r in (prev_record, cur_record):
        if r.get("catalogue_version") != version or r.get("scoring_version") != cfg["scoring_version"]:
            raise NotComparable("a run was scored under another catalogue or scoring version: restate it first")
    return explain(catalogue, prev_record, cur_record, history, config)


if __name__ == "__main__":
    # usage: score.py catalogue.json snap1.json [snap2.json ...]  -> time series with explanations
    cat = json.load(open(sys.argv[1]))
    snaps = [json.load(open(p)) for p in sys.argv[2:]]
    series = []
    for i, s in enumerate(snaps):
        row = score(cat, s, snaps[:i])
        if i:
            row["moved_by"] = explain(cat, snaps[i - 1], s, snaps[:i - 1])
        series.append(row)
    json.dump(series, sys.stdout, indent=1)
