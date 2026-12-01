#!/usr/bin/env python3
"""People-side assessment engine (ASM-002, ASM-019, ASM-003 first slice).

Loads one extract (rows in the canonical schema, see SCHEMA) into an in-memory SQLite database, derives spans and
layers, runs every check in a pack and returns findings. Stdlib only, so it runs anywhere the tests run.

Privacy rules enforced here, not left to the pack author:
- Every check declares an output level. `organisation` and `aggregate` detail rows are groups; any group with fewer
  than MIN_COHORT people is suppressed. `restricted` checks return counts plus sha256-truncated ids only.
- No pay amount for an individual ever leaves the engine; detail rows carry counts, ratios and medians of groups.
"""
import hashlib, json, math, sqlite3, statistics, sys
from collections import defaultdict

MIN_COHORT = 5
SCHEMA = ["id", "manager", "org", "mlevel", "profile", "family", "is_manager", "grade", "grade_profile",
          "compa_ratio", "penetration", "base_pay", "fte", "gender", "hire_date", "location", "rating"]
NUMERIC = {"mlevel", "is_manager", "compa_ratio", "penetration", "base_pay", "fte", "rating"}
LEVELS = ("organisation", "aggregate", "restricted")


def _num(v):
    if v in (None, ""):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def normalise(rows):
    """Rows (dicts with SCHEMA keys, strings allowed) -> clean dicts; numbers as float or None, blanks as None."""
    out = []
    for r in rows:
        x = {k: (_num(r.get(k)) if k in NUMERIC else (r.get(k) or None)) for k in SCHEMA}
        if x["id"] is None:
            raise ValueError("every row needs an id")
        out.append(x)
    return out


def derive(rows):
    """Add span (direct reports), layer (1 = top) and tenure_years per row. A row managed by itself, or whose
    manager is not in the extract, is a top of its own tree."""
    by_id = {r["id"]: r for r in rows}
    reports = defaultdict(int)
    for r in rows:
        if r["manager"] and r["manager"] != r["id"] and r["manager"] in by_id:
            reports[r["manager"]] += 1

    def layer(r, seen=()):
        m = r["manager"]
        if not m or m == r["id"] or m not in by_id or m in seen:
            return 1
        return 1 + layer(by_id[m], seen + (r["id"],))

    for r in rows:
        r["span"] = reports.get(r["id"], 0)
        r["layer"] = layer(r)
        r["top"] = 1 if r["layer"] == 1 else 0
        r["female"] = None if r["gender"] not in ("F", "M") else (1 if r["gender"] == "F" else 0)
        r["pay_fte"] = (r["base_pay"] / r["fte"]) if r["base_pay"] and r["fte"] else None
    return rows


def load(rows):
    db = sqlite3.connect(":memory:")
    cols = SCHEMA + ["span", "layer", "top", "female", "pay_fte"]
    db.execute(f"CREATE TABLE worker ({', '.join(cols)})")
    db.executemany(f"INSERT INTO worker VALUES ({', '.join('?' * len(cols))})", [[r[c] for c in cols] for r in rows])
    db.row_factory = sqlite3.Row
    return db


def _hash(v):
    return hashlib.sha256(str(v).encode()).hexdigest()[:16]


# ---------- builtins: checks that need more than one SQL statement ----------

def _ols(X, y):
    """Least squares by normal equations with a small ridge for stability. Returns coefficients."""
    k = len(X[0])
    A = [[sum(X[i][a] * X[i][b] for i in range(len(X))) + (1e-9 if a == b else 0) for b in range(k)] for a in range(k)]
    v = [sum(X[i][a] * y[i] for i in range(len(X))) for a in range(k)]
    for c in range(k):  # Gauss-Jordan with partial pivoting
        p = max(range(c, k), key=lambda r: abs(A[r][c]))
        A[c], A[p], v[c], v[p] = A[p], A[c], v[p], v[c]
        if abs(A[c][c]) < 1e-12:
            continue
        for r in range(k):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [A[r][j] - f * A[c][j] for j in range(k)]
                v[r] -= f * v[c]
    return [v[i] / A[i][i] if abs(A[i][i]) > 1e-12 else 0.0 for i in range(k)]


def adjusted_gap(db, params):
    """Unexplained gender gap: ln(pay per FTE) ~ female + controls (one-hot). Metric = |gap| as a share."""
    controls = params.get("controls", ["grade", "mlevel", "location"])
    rows = [dict(r) for r in db.execute("SELECT * FROM worker WHERE female IS NOT NULL AND pay_fte > 0")]
    if len(rows) < params.get("min_n", 30) or len({r["female"] for r in rows}) < 2:
        return {"metric": None, "population": len(rows), "detail": [], "note": "too few people to model"}
    levels = {c: sorted({str(r[c]) for r in rows})[1:] for c in controls}  # drop first level as baseline
    X = [[1.0, float(r["female"])] + [1.0 if str(r[c]) == lv else 0.0 for c in controls for lv in levels[c]] for r in rows]
    y = [math.log(r["pay_fte"]) for r in rows]
    beta = _ols(X, y)
    gap = 1 - math.exp(beta[1])  # positive = women paid less, holding controls equal
    return {"metric": round(abs(gap), 4), "population": len(rows),
            "detail": [{"measure": "unexplained gap (women vs men)", "value": round(gap, 4),
                        "controls": ", ".join(controls), "n": len(rows)}]}


def category_gaps(db, params):
    """Gap in median pay per FTE by worker category (equal-value proxy). Metric = categories at or over the trigger."""
    by = params.get("category", ["grade"])
    trigger = params.get("trigger", 0.05)
    groups = defaultdict(lambda: {"F": [], "M": []})
    for r in db.execute(f"SELECT {', '.join(by)}, gender, pay_fte FROM worker WHERE gender IN ('F','M') AND pay_fte > 0"):
        groups[tuple(str(r[c]) for c in by)][r["gender"]].append(r["pay_fte"])
    detail, flagged, assessable = [], 0, 0
    for key, g in sorted(groups.items()):
        n = len(g["F"]) + len(g["M"])
        if n < MIN_COHORT or min(len(g["F"]), len(g["M"])) < 2:
            continue  # suppressed: too small to report or to compare
        assessable += 1
        gap = 1 - statistics.median(g["F"]) / statistics.median(g["M"])
        hit = abs(gap) >= trigger
        flagged += hit
        detail.append({"category": " / ".join(key), "n": n, "women": len(g["F"]), "men": len(g["M"]),
                       "median_gap": round(gap, 4), "at_or_over_trigger": hit})
    return {"metric": flagged, "population": assessable, "detail": detail}


def headline_gap(db, params):
    """Unadjusted mean and median gap in pay per FTE, plus share of women by pay quartile (UK / EU style)."""
    rows = [dict(r) for r in db.execute("SELECT gender, pay_fte FROM worker WHERE gender IN ('F','M') AND pay_fte > 0")]
    f = [r["pay_fte"] for r in rows if r["gender"] == "F"]
    m = [r["pay_fte"] for r in rows if r["gender"] == "M"]
    if len(f) < MIN_COHORT or len(m) < MIN_COHORT:
        return {"metric": None, "population": len(rows), "detail": [], "note": "too few people to report"}
    mean_gap = 1 - statistics.mean(f) / statistics.mean(m)
    median_gap = 1 - statistics.median(f) / statistics.median(m)
    srt = sorted(rows, key=lambda r: r["pay_fte"])
    q = len(srt) / 4
    detail = [{"measure": "mean gap", "value": round(mean_gap, 4)}, {"measure": "median gap", "value": round(median_gap, 4)}]
    for i, name in enumerate(["lower", "lower middle", "upper middle", "upper"]):
        band = srt[round(i * q): round((i + 1) * q)]
        detail.append({"measure": f"women in {name} quartile", "value": round(sum(r["gender"] == "F" for r in band) / len(band), 4)})
    return {"metric": round(abs(median_gap), 4), "population": len(rows), "detail": detail}


def new_hire_premium(db, params):
    """Compression: recent hires paid above the median of longer-serving peers in the same profile and grade profile."""
    as_of, years = params["as_of"], params.get("recent_years", 2)
    cut = f"{int(as_of[:4]) - years}{as_of[4:]}"
    groups = defaultdict(list)
    for r in db.execute("SELECT id, profile, grade_profile, hire_date, pay_fte FROM worker WHERE pay_fte > 0"):
        groups[(r["profile"], r["grade_profile"])].append(dict(r))
    bad, pop = [], 0
    for g in groups.values():
        old = [r["pay_fte"] for r in g if r["hire_date"] and r["hire_date"] < cut]
        new = [r for r in g if r["hire_date"] and r["hire_date"] >= cut]
        if len(old) < 2 or not new:
            continue
        med = statistics.median(old)
        pop += len(new)
        bad += [r for r in new if r["pay_fte"] > med]
    return {"metric": len(bad), "population": pop, "evidence": sorted(_hash(r["id"]) for r in bad)}


BUILTINS = {f.__name__: f for f in (adjusted_gap, category_gaps, headline_gap, new_hire_premium)}


# ---------- runner ----------

def _status(metric, chk):
    if metric is None:
        return "not_assessable"
    return "green" if metric <= chk["green_max"] else "amber" if metric <= chk["amber_max"] else "red"


def run_check(db, chk, as_of):
    level = chk["output_level"]
    if level not in LEVELS:
        raise ValueError(f"{chk['id']}: output_level must be one of {LEVELS}")
    res = {"id": chk["id"], "pack": chk["pack"], "title": chk["title"], "catalogue_ref": chk.get("catalogue_ref"),
           "output_level": level, "basis": chk["basis"]}
    if "builtin" in chk:
        out = BUILTINS[chk["builtin"]](db, dict(chk.get("params", {}), as_of=as_of))
    else:
        row = db.execute(chk["metric_sql"]).fetchone()
        out = {"metric": row["metric"], "population": row["population"]}
        if chk.get("detail_sql"):
            out["detail"] = [dict(r) for r in db.execute(chk["detail_sql"])]
        if chk.get("evidence_sql"):
            out["evidence"] = sorted(_hash(r[0]) for r in db.execute(chk["evidence_sql"]))
    metric = out.get("metric")
    if isinstance(metric, float):
        metric = round(metric, 4)
    detail = out.get("detail", [])
    if level != "restricted":  # group rows only, small groups suppressed
        suppressed = [d for d in detail if "n" in d and d["n"] < MIN_COHORT]
        detail = [d for d in detail if not ("n" in d and d["n"] < MIN_COHORT)]
        if suppressed:
            res["suppressed_groups"] = len(suppressed)
    res.update(metric=metric, population=out.get("population"), status=_status(metric, chk), detail=detail)
    if level == "restricted":
        res["evidence"] = out.get("evidence", [])
    elif out.get("evidence"):
        res["evidence_count"] = len(out["evidence"])  # ids are never shown above restricted level
    if out.get("note"):
        res["note"] = out["note"]
    return res


def run_pack(pack, rows, as_of):
    db = load(derive(normalise(rows)))
    return {"pack": pack["pack"], "as_of": as_of, "population": len(rows),
            "results": [run_check(db, c, as_of) for c in pack["checks"]]}


def read_tsv(path):
    import csv
    aliases = {"base_pay_usd": "base_pay"}  # extracts may name the currency; the engine compares within one extract
    with open(path, newline="") as f:
        return [{aliases.get(k, k): v for k, v in r.items()} for r in csv.DictReader(f, delimiter="\t")]


if __name__ == "__main__":
    # usage: engine.py packs/people.json extract.tsv [as_of]
    pack = json.load(open(sys.argv[1]))
    as_of = sys.argv[3] if len(sys.argv) > 3 else "2026-12-01"
    json.dump(run_pack(pack, read_tsv(sys.argv[2]), as_of), sys.stdout, indent=1)
