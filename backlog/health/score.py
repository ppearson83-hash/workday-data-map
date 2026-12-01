#!/usr/bin/env python3
"""Tenant Health Score: a credit-score style number (300-850) per extract, with pillar scores,
coverage, hard caps and an explanation of what moved it. Stdlib only. Design: backlog/health/SCORE.md.

Inputs (plain dicts, so a run can be stored as JSON and rescored later):
  catalogue: [{"id", "pillar": data|config|integration, "severity": 1-5}, ...]
  snapshot:  {"run_id", "extracted_at", "results": {check_id: {"status": green|amber|red|error|skipped}}}
  history:   earlier snapshots, oldest first (used for repeat-finding weight and deltas)
"""
import json, sys

SCORING_VERSION = "1.0"
FLOOR, CEIL = 300, 850
PILLAR_WEIGHTS = {"config": 0.40, "data": 0.35, "integration": 0.25}
SEVERITY_WEIGHT = {1: 1, 2: 2, 3: 4, 4: 7, 5: 10}          # audit-grade findings dominate
STATUS_CREDIT = {"green": 1.0, "amber": 0.5, "red": 0.0}     # error/skipped: not scored, lowers coverage
VALID_STATUS = set(STATUS_CREDIT) | {"error", "skipped"}
REPEAT_AFTER, REPEAT_MULT = 3, 1.5                           # red in 3+ consecutive extracts weighs 1.5x
MIN_COVERAGE = 0.6                                           # below this the score is "not scored" (thin file)
CAPS = [(3, 579), (1, 669)]                                  # open severity-5 reds -> score cannot exceed
BANDS = [(800, "Exceptional"), (740, "Very good"), (670, "Good"), (580, "Fair"), (FLOOR, "Poor")]


def band(score):
    return next(name for lo, name in BANDS if score >= lo)


def red_streak(check_id, snapshot, history):
    n = 0
    for snap in [snapshot] + list(reversed(history)):
        if snap["results"].get(check_id, {}).get("status") == "red":
            n += 1
        else:
            break
    return n


def score(catalogue, snapshot, history=()):
    history = list(history)
    for c in catalogue:
        sev = c["severity"]
        if c["pillar"] not in PILLAR_WEIGHTS or isinstance(sev, bool) or not isinstance(sev, int) \
                or sev not in SEVERITY_WEIGHT:
            raise ValueError(f"check {c['id']}: unknown pillar {c['pillar']!r} or severity {sev!r}")
    for cid, r in snapshot["results"].items():
        if r.get("status") not in VALID_STATUS:
            raise ValueError(f"check {cid}: unknown status {r.get('status')!r}")
    checks = {c["id"]: c for c in catalogue}
    pillars, lost = {}, {}
    for p in PILLAR_WEIGHTS:
        rows = [c for c in catalogue if c["pillar"] == p]
        total_w = earned = scored_w = 0.0
        weights = {}
        for c in rows:
            w = SEVERITY_WEIGHT[int(c["severity"])]
            st = snapshot["results"].get(c["id"], {}).get("status", "skipped")
            if st == "red" and red_streak(c["id"], snapshot, history) >= REPEAT_AFTER:
                w *= REPEAT_MULT
            total_w += w
            if st in STATUS_CREDIT:
                scored_w += w
                earned += w * STATUS_CREDIT[st]
                weights[c["id"]] = (w, STATUS_CREDIT[st])
        health = earned / scored_w if scored_w else None
        pillars[p] = {"health": health, "coverage": scored_w / total_w if total_w else 0.0,
                      "checks": len(rows), "scored": len(weights)}
        for cid, (w, credit) in weights.items():
            lost[cid] = (p, w * (1 - credit) / scored_w)
    live = {p: v for p, v in pillars.items() if v["health"] is not None}
    pw = sum(PILLAR_WEIGHTS[p] for p in live)
    health = sum(PILLAR_WEIGHTS[p] * v["health"] for p, v in live.items()) / pw if pw else 0.0
    # points each check lost versus a perfect pass, on the 300-850 scale, using the same re-weighting as health
    contrib = {cid: -(CEIL - FLOOR) * PILLAR_WEIGHTS[p] * share / pw for cid, (p, share) in lost.items()}
    present = sum(PILLAR_WEIGHTS[p] for p, v in pillars.items() if v["checks"])
    coverage = sum(PILLAR_WEIGHTS[p] * v["coverage"] for p, v in pillars.items()) / present if present else 0.0
    raw = round(FLOOR + (CEIL - FLOOR) * health)
    sev5_red = sorted(cid for cid, c in checks.items() if int(c["severity"]) == 5
                      and snapshot["results"].get(cid, {}).get("status") == "red")
    cap = next((limit for n, limit in CAPS if len(sev5_red) >= n), CEIL)
    final = min(raw, cap)
    for p, v in pillars.items():
        v["score"] = None if v["health"] is None else round(FLOOR + (CEIL - FLOOR) * v["health"])
    return {"run_id": snapshot.get("run_id"), "extracted_at": snapshot.get("extracted_at"),
            "scoring_version": SCORING_VERSION, "score": final if coverage >= MIN_COVERAGE else None,
            "uncapped": raw, "cap": cap if cap < CEIL else None, "capped_by": sev5_red if cap < CEIL else [],
            "band": band(final) if coverage >= MIN_COVERAGE else "Not scored (coverage too low)",
            "coverage": round(coverage, 3), "pillars": pillars,
            "reason_codes": [cid for cid, v in sorted(contrib.items(), key=lambda kv: kv[1]) if v < 0][:4],
            "contributions": {k: round(v, 2) for k, v in contrib.items()}}


def explain(catalogue, prev_snap, cur_snap, history=()):
    """What moved the score between two extracts. Both are scored with the SAME catalogue and scoring
    version (re-score the earlier run if the catalogue changed), so the movement is like for like."""
    history = list(history)
    a = score(catalogue, prev_snap, history)
    b = score(catalogue, cur_snap, history + [prev_snap])
    moves = []
    for cid in sorted(set(a["contributions"]) | set(b["contributions"])):
        d = b["contributions"].get(cid, 0) - a["contributions"].get(cid, 0)
        sa = prev_snap["results"].get(cid, {}).get("status", "skipped")
        sb = cur_snap["results"].get(cid, {}).get("status", "skipped")
        if abs(d) >= 0.5 or sa != sb:
            moves.append({"check": cid, "from": sa, "to": sb, "points": round(d, 1) + 0.0})
    moves.sort(key=lambda m: -abs(m["points"]))
    notes = []
    if a["cap"] != b["cap"]:
        note = f"cap changed from {a['cap'] or 'none'} to {b['cap'] or 'none'}"
        cleared = sorted(set(a["capped_by"]) - set(b["capped_by"]))
        new = sorted(set(b["capped_by"]) - set(a["capped_by"]))
        if cleared:
            note += f"; lifted because {', '.join(cleared)} no longer red"
        if new:
            note += f"; set because {', '.join(new)} turned red"
        notes.append(note)
    if abs(a["coverage"] - b["coverage"]) >= 0.05:
        notes.append(f"coverage moved from {a['coverage']:.0%} to {b['coverage']:.0%}, which changes how much the "
                     "remaining checks weigh")
    sa, sb = a["score"], b["score"]
    return {"from": sa, "to": sb, "delta": None if sa is None or sb is None else sb - sa,
            "uncapped_delta": None if sa is None or sb is None else b["uncapped"] - a["uncapped"], "moves": moves, "notes": notes}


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
