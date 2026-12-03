#!/usr/bin/env python3
"""People-side assessment engine (ASM-002, ASM-019, ASM-003 first slice).

Loads one extract (rows in the canonical schema, see SCHEMA) into an in-memory SQLite database, derives spans and
layers, runs every check in a pack and returns findings. Stdlib only, so it runs anywhere the tests run.

Privacy. Packs are code: they are reviewed in a pull request like any other change, and a pack author who sets out
to leak can (an aggregate over a cleverly chosen subgroup cannot be told apart from an honest one). The engine
guards against accidental leaks and rejects the obvious shapes:
- Every check declares an output level. Detail rows at any level must carry `n` (group size) or a `measure`/`field`
  label, may not carry id, pay or rating columns, and may not contain a worker id as a value.
- Groups with fewer than MIN_COHORT people are suppressed; when the suppressed groups together hold fewer than
  MIN_COHORT people, the next smallest group is suppressed too, so the total minus the shown rows never isolates
  a person (secondary suppression).
- SQL that lists members (GROUP_CONCAT) or picks one person's pay (MIN/MAX over pay) is refused.
- `restricted` checks add keyed, truncated hashes of worker ids; nothing else about a person.

Privacy controls (ASM-003):
- The minimum cohort is set per pack (`min_cohort`, never below MIN_COHORT); every builtin and every group rule uses
  the pack's value.
- Every suppression is logged without values: `suppression_log` in the results (check, reason, how many groups) and
  the `assessment.privacy` logger.
- Special-category fields (SPECIAL_CATEGORY: gender and the like) may group an aggregate but never appear in
  evidence rows; evidence SQL that reads one is refused. `for_prompt` is the only shape of results that may go to a
  model: no evidence, no hashes, no special-category keys.
- Differencing: pass the earlier run's results as `prior`. A check whose population moved by 1 to min_cohort - 1 is
  withheld; a group whose size moved that way is suppressed (with secondary suppression after it); a check on
  special-category data whose definition changed (a threshold, a control) is withheld. The pack records only the
  sizes it released, so the record never holds a suppressed cell.
"""
import re
import datetime, hashlib, hmac, json, logging, math, secrets, sqlite3, statistics, sys
from collections import defaultdict
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "benchmarks"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "interview"))
import library  # noqa: E402
import interview  # noqa: E402

MIN_COHORT = 5
SCHEMA = ["id", "manager", "org", "mlevel", "profile", "family", "is_manager", "grade", "grade_profile",
          "compa_ratio", "penetration", "base_pay", "fte", "gender", "hire_date", "location", "rating"]
# Optional project-side fields (ASM-021, definitions from PSA-018, blueprint/psa/project_span/definition.txt):
# project_span = distinct people on active customer projects the worker manages; combined_span = distinct people in
# direct reports or project members, counted once. combined_span is never estimated: span + project_span would count
# a report who is also a project member twice and so hide narrow spans. Blank stays unknown (never 0).
OPTIONAL = ["project_span", "combined_span"]
NUMERIC = {"mlevel", "is_manager", "compa_ratio", "penetration", "base_pay", "fte", "rating", "project_span", "combined_span"}
ANNOTATION_KINDS = {"task_based": "task-based team (work is standardised, so a wide span is by design)",
                    "player_coach": "player-coach (the lead does the team's work as well as leading it)",
                    "interim": "interim structure (temporary while a change completes)"}
LEVELS = ("organisation", "aggregate", "restricted")
FORBIDDEN_DETAIL = {"id", "manager", "base_pay", "pay_fte", "compa_ratio", "penetration", "hire_date", "rating",
                    "worker", "approver"}
# Special-category data (UK GDPR Art. 9 and the like). They may group an aggregate; they never describe one person.
SPECIAL_CATEGORY = {"gender", "female", "sex", "ethnicity", "race", "religion", "belief", "disability", "health",
                    "sexual_orientation", "gender_identity", "trade_union", "union_membership", "political_opinion",
                    "genetic", "biometric", "pregnancy", "marital_status"}
_SPECIAL_SQL = re.compile(r"\b(" + "|".join(sorted(SPECIAL_CATEGORY)) + r")\b", re.I)
PRIVACY_LOG = logging.getLogger("assessment.privacy")
GENDER = {"f": "F", "female": "F", "woman": "F", "w": "F", "m": "M", "male": "M", "man": "M"}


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
        x = {k: (_num(r.get(k)) if k in NUMERIC else (r.get(k) or None)) for k in SCHEMA + OPTIONAL}
        if x["id"] is None:
            raise ValueError("every row needs an id")
        if x["gender"]:
            x["gender"] = GENDER.get(str(x["gender"]).strip().lower(), x["gender"])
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

    memo = {}

    def layer(r):  # iterative, so deep chains do not hit the recursion limit; a cycle is cut where it repeats
        chain, seen, cur = [], set(), r
        while cur["id"] not in memo:
            m = cur["manager"]
            chain.append(cur["id"])
            seen.add(cur["id"])
            if not m or m == cur["id"] or m not in by_id or m in seen:
                memo[cur["id"]] = 1
                chain.pop()
                break
            cur = by_id[m]
        base = memo[cur["id"]]
        for i, cid in enumerate(reversed(chain), 1):
            memo[cid] = base + i
        return memo[r["id"]]

    for r in rows:
        r["span"] = reports.get(r["id"], 0)
        for k in OPTIONAL:
            r[k] = None if r.get(k) is None else int(r[k])
        c, p = r.get("combined_span"), r.get("project_span")
        # only the lower bound holds on any extract: span counts reports present in the extract, so a filtered extract
        # can show a span below the true one and the upper bound span + project_span would reject valid rows
        if c is not None and (c < r["span"] or (p is not None and c < p)):
            raise ValueError(f"{r['id']}: combined_span {c} is below max(span, project_span)")
        r["layer"] = layer(r)
        r["top"] = 1 if r["layer"] == 1 else 0
        r["female"] = None if r["gender"] not in ("F", "M") else (1 if r["gender"] == "F" else 0)
        r["pay_fte"] = (r["base_pay"] / r["fte"]) if r["base_pay"] and r["fte"] else None
    return rows


def load(rows):
    db = sqlite3.connect(":memory:")
    cols = SCHEMA + OPTIONAL + ["span", "layer", "top", "female", "pay_fte"]
    db.execute(f"CREATE TABLE worker ({', '.join(cols)})")
    db.executemany(f"INSERT INTO worker VALUES ({', '.join('?' * len(cols))})", [[r.get(c) for c in cols] for r in rows])
    db.row_factory = sqlite3.Row
    return db


# Event and transaction layer (ASM-011): history the people extract cannot hold. Each table's columns, in order.
# bp_step: one row per step of a business process instance; waiting_on is who the step waited on (manager,
# hr_partner, finance_partner, employee, other); approver is a pseudonymous key for the person it waited on (never a
# worker id), so a group can be counted in people; absent_no_delegate = 1 when that person was on approved absence
# with no delegate while it waited; completed is blank while the step is open; outcome is approved, sent_back,
# rescinded, corrected, cancelled or open.
EXTRA = {
    "bp_step": ["process", "instance", "step", "step_order", "waiting_on", "approver", "absent_no_delegate", "started",
                "completed", "outcome"],
    "period_close": ["period", "period_end", "closed"],
    "journal": ["journal", "period", "posted", "source"],
    "time_block": ["worker", "project", "work_date", "hours", "billable", "billed"],
    "account_reconciliation": ["account", "period", "due", "certified"],
    "project_plan": ["project", "revenue", "cost", "budget_cost", "estimate_at_completion"],
    "holiday": ["holiday_date"],
    # Data quality and configuration integrity (TH-010). worker_record: one row per employment record, active and
    # terminated, so dates can be compared field to field; person_key is a keyed hash of legal name and date of birth
    # made by the connector (never the name, the date of birth or a national id), so two records of one person share
    # it; age_at_hire is a whole number of years. assignment: which cost centre, location, supervisory organisation or
    # job profile each active worker is on; org_object: whether each such object is active. report_field: one row per
    # field a custom report, web-service report, integration or calculated field uses (names of the field and report
    # as Workday shows them; no data).
    "worker_record": ["worker", "hired", "original_hire", "terminated", "age_at_hire", "person_key", "active"],
    "assignment": ["worker", "kind", "object"],
    "org_object": ["kind", "object", "active"],
    "report_field": ["report", "field", "used_by"],
    # Staff-side pack (TH-022). pay_result: one row per pay result in a period; worker is a keyed hash made in the
    # pull (never the worker id), so results of one person in a period can be counted once; retro = 1 when the result
    # carries a retro payment, error = 1 when it was reversed or corrected.
    "pay_result": ["period", "worker", "retro", "error"],
}
# Tables of the health packs (TH-010 data quality, TH-022 staff side): not event tables, so event_extract skips them
PACK_TABLES = {"worker_record", "assignment", "org_object", "report_field", "pay_result"}
OBJECT_KINDS = {"cost_center", "location", "supervisory_organization", "job_profile"}
USED_BY = {"report", "web_service", "integration", "calculated_field"}
WAITING_ON = {"manager", "hr_partner", "finance_partner", "employee", "other"}
EXTRA_FLAGS = {"absent_no_delegate", "billable", "billed", "active", "retro", "error"}
EXTRA_NUMBERS = {"step_order", "hours", "revenue", "cost", "budget_cost", "estimate_at_completion",
                 "age_at_hire"}
EXTRA_DATES = {"started", "completed", "period_end", "closed", "posted", "work_date", "due", "certified", "holiday_date",
               "hired", "original_hire", "terminated"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _extra_value(table, col, v):
    """Types the value so SQL compares like with like, whatever the extract's format (CSV gives text)."""
    if col == "person_key":  # a blank key would make every blank record one person
        v = str(v).strip() if v is not None else None
    if v is None or v == "":
        return None
    if col in EXTRA_FLAGS:
        if str(v).strip() not in ("0", "1"):
            raise ValueError(f"{table}.{col} must be 0 or 1, not {v!r}")
        return int(str(v).strip())
    if col in EXTRA_NUMBERS:
        return float(v)
    if col in EXTRA_DATES:
        if not _DATE.match(str(v)):
            raise ValueError(f"{table}.{col} must be a date (YYYY-MM-DD), not {v!r}")
        return str(v)[:10]
    return str(v)


class _Median:
    """median(x): the middle value of a group (the mean of the two middle ones for an even count); NULLs ignored."""
    def __init__(self):
        self.v = []

    def step(self, x):
        if x is not None:
            self.v.append(x)

    def finalize(self):
        if not self.v:
            return None
        v, n = sorted(self.v), len(self.v)
        return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def _wait_days(db):
    """wait_days(start, end): days a step waited, and table wait_unit(business, unit) saying which days they are.

    With a holiday calendar (the holiday table, ASM-027) a wait counts business days: weekdays after the start up to
    and including the end that are not holidays. Without one it counts calendar days, as before."""
    holidays = {r[0] for r in db.execute("SELECT holiday_date FROM holiday") if r[0]}
    business = bool(holidays)

    def wait_days(start, end):
        if not start or not end:
            return None
        a, b = datetime.date.fromisoformat(str(start)[:10]), datetime.date.fromisoformat(str(end)[:10])
        if not business or b <= a:
            return (b - a).days
        n, d = 0, a
        while d < b:
            d += datetime.timedelta(days=1)
            n += d.weekday() < 5 and d.isoformat() not in holidays
        return n

    def work_days(start, end):
        """Working days from start to end: weekdays after the start up to and including the end, less holidays.
        Unlike wait_days it never falls back to calendar days (TH-022: a staff request's wait is in working days)."""
        if not start or not end:
            return None
        a, b = datetime.date.fromisoformat(str(start)[:10]), datetime.date.fromisoformat(str(end)[:10])
        n, d = 0, a
        while d < b:
            d += datetime.timedelta(days=1)
            n += d.weekday() < 5 and d.isoformat() not in holidays
        return n

    db.create_function("wait_days", 2, wait_days, deterministic=True)
    db.create_function("work_days", 2, work_days, deterministic=True)
    db.create_aggregate("median", 1, _Median)
    db.execute("CREATE TABLE wait_unit (business, unit)")
    db.execute("INSERT INTO wait_unit VALUES (?, ?)", (int(business), "business days" if business else "calendar days"))


def load_extra(db, extra, as_of):
    """Add the event and transaction tables, and `run_date(as_of)` so SQL can age open items."""
    db.execute("CREATE TABLE run_date (as_of)")
    db.execute("INSERT INTO run_date VALUES (?)", (as_of,))
    for name, cols in EXTRA.items():
        db.execute(f"CREATE TABLE {name} ({', '.join(cols)})")
    for name, rows in (extra or {}).items():
        if name not in EXTRA:
            raise ValueError(f"unknown event table {name!r}; expected one of {sorted(EXTRA)}")
        cols = EXTRA[name]
        for r in rows:
            if set(r) - set(cols):
                raise ValueError(f"{name}: unexpected columns {sorted(set(r) - set(cols))}")
            if name == "bp_step" and r.get("waiting_on") not in WAITING_ON:
                raise ValueError(f"bp_step: waiting_on must be one of {sorted(WAITING_ON)}")
            if name in ("assignment", "org_object") and r.get("kind") not in OBJECT_KINDS:
                raise ValueError(f"{name}: kind must be one of {sorted(OBJECT_KINDS)}")
            if name == "report_field" and r.get("used_by") not in USED_BY:
                raise ValueError(f"report_field: used_by must be one of {sorted(USED_BY)}")
        db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(cols))})",
                       [[_extra_value(name, c, r.get(c)) for c in cols] for r in rows])
    _wait_days(db)
    ids = {r[0] for r in db.execute("SELECT id FROM worker")}
    if ids & {r[0] for r in db.execute("SELECT approver FROM bp_step")}:
        raise ValueError("bp_step.approver must be a pseudonymous key, not a worker id")
    if ids & {r[0] for r in db.execute("SELECT worker FROM pay_result")}:
        raise ValueError("pay_result.worker must be a keyed hash, not a worker id")
    if ids & {r[0] for r in db.execute("SELECT person_key FROM worker_record")}:
        raise ValueError("worker_record.person_key must be a keyed hash, not a worker id")
    if db.execute("SELECT COUNT(*) - COUNT(DISTINCT period) FROM period_close").fetchone()[0]:
        raise ValueError("period_close: each period must appear once")
    if db.execute("SELECT COUNT(*) FROM journal WHERE period NOT IN (SELECT period FROM period_close)").fetchone()[0]:
        raise ValueError("journal: every journal's period must be in period_close")
    return db


def _hash(v, salt):
    """Keyed hash: without the run's salt an id cannot be recovered by hashing every possible id."""
    return hmac.new(salt.encode(), str(v).encode(), hashlib.sha256).hexdigest()[:16]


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
    women = sum(r["female"] for r in rows)
    k = params.get("min_cohort", MIN_COHORT)
    if len(rows) < max(params["min_n"], k) or min(women, len(rows) - women) < k:
        return {"metric": None, "population": len(rows), "detail": [], "note": "too few people of each gender to model"}
    levels = {c: sorted({str(r[c]) for r in rows})[1:] for c in controls}  # drop first level as baseline
    X = [[1.0, float(r["female"])] + [1.0 if str(r[c]) == lv else 0.0 for c in controls for lv in levels[c]] for r in rows]
    y = [math.log(r["pay_fte"]) for r in rows]
    beta = _ols(X, y)
    gap = 1 - math.exp(beta[1])  # positive = women paid less, holding controls equal
    return {"metric": round(abs(gap), 4), "signed_metric": round(gap, 4), "population": len(rows),
            "detail": [{"measure": "unexplained gap (women vs men)", "value": round(gap, 4),
                        "controls": ", ".join(controls), "n": len(rows)}]}


def category_gaps(db, params):
    """Gap in median pay per FTE by worker category (equal-value proxy). Metric = categories at or over the trigger."""
    by = params.get("category", ["grade"])
    trigger = params["trigger"]  # no default: every threshold comes from the pack and the library
    groups = defaultdict(lambda: {"F": [], "M": []})
    for r in db.execute(f"SELECT {', '.join(by)}, gender, pay_fte FROM worker WHERE gender IN ('F','M') AND pay_fte > 0"):
        groups[tuple(str(r[c]) for c in by)][r["gender"]].append(r["pay_fte"])
    k = params.get("min_cohort", MIN_COHORT)
    detail, flagged, assessable, suppressed = [], 0, 0, 0
    for key, g in sorted(groups.items()):
        n = len(g["F"]) + len(g["M"])
        if min(len(g["F"]), len(g["M"])) < k:
            suppressed += 1  # each gender's median is a group statistic, so each needs MIN_COHORT people
            continue
        assessable += 1
        gap = 1 - statistics.median(g["F"]) / statistics.median(g["M"])
        hit = abs(gap) >= trigger
        flagged += hit
        detail.append({"category": " / ".join(key), "n": n, "women": len(g["F"]), "men": len(g["M"]),
                       "median_gap": round(gap, 4), "at_or_over_trigger": hit})
    return {"metric": flagged if assessable else None, "population": assessable, "detail": detail,
            "suppressed": suppressed,
            "note": None if assessable else f"no category has at least {k} women and {k} men"}


def headline_gap(db, params):
    """Unadjusted mean and median gap in pay per FTE, plus share of women by pay quartile (UK / EU style)."""
    rows = [dict(r) for r in db.execute("SELECT gender, pay_fte FROM worker WHERE gender IN ('F','M') AND pay_fte > 0")]
    f = [r["pay_fte"] for r in rows if r["gender"] == "F"]
    m = [r["pay_fte"] for r in rows if r["gender"] == "M"]
    if len(f) < params.get("min_cohort", MIN_COHORT) or len(m) < params.get("min_cohort", MIN_COHORT):
        return {"metric": None, "population": len(rows), "detail": [], "note": "too few people to report"}
    mean_gap = 1 - statistics.mean(f) / statistics.mean(m)
    median_gap = 1 - statistics.median(f) / statistics.median(m)
    srt = sorted(rows, key=lambda r: r["pay_fte"])
    q = len(srt) / 4
    detail = [{"measure": "mean gap", "value": round(mean_gap, 4)}, {"measure": "median gap", "value": round(median_gap, 4)}]
    for i, name in enumerate(["lower", "lower middle", "upper middle", "upper"]):
        band = srt[round(i * q): round((i + 1) * q)]
        detail.append({"measure": f"women in {name} quartile", "value": round(sum(r["gender"] == "F" for r in band) / len(band), 4)})
    return {"metric": round(abs(median_gap), 4), "signed_metric": round(median_gap, 4), "population": len(rows),
            "detail": detail}


def new_hire_premium(db, params):
    """Compression: recent hires paid above the median of longer-serving peers in the same profile and grade profile."""
    as_of, years = params["as_of"], params["recent_years"]
    cut = f"{int(as_of[:4]) - years}{as_of[4:]}"
    groups = defaultdict(list)
    for r in db.execute("SELECT id, profile, grade_profile, hire_date, pay_fte FROM worker WHERE pay_fte > 0 "
                        "AND profile IS NOT NULL AND grade_profile IS NOT NULL AND hire_date <= ?", (as_of,)):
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
    return {"metric": len(bad), "population": pop, "evidence_ids": [r["id"] for r in bad]}


BUILTINS = {f.__name__: f for f in (adjusted_gap, category_gaps, headline_gap, new_hire_premium)}


# ---------- runner ----------

def _status(metric, chk):
    if metric is None:
        return "not_assessable"
    return "green" if metric <= chk["green_max"] else "amber" if metric <= chk["amber_max"] else "red"


RISKY_SQL = re.compile(r"group_concat|\b(min|max)\s*\(\s*[\w.]*(base_pay|pay_fte)", re.I)


NO_PROJECT_SPAN = ("This extract has no project span, so people are counted as managers on line reports only: a "
                   "project manager with few line reports reads as narrow, and one with none is not counted at all. "
                   "Catalogue ORG-01 and ORG-04 name the project-side source (PSA-018).")


def annotations_digest(anns):
    """Fingerprint of the loaded annotations, so the team sheets and the results can be shown to use the same ones."""
    return hashlib.sha256(json.dumps(anns, sort_keys=True).encode()).hexdigest()[:16] if anns else None


def load_annotations(annotations, rows, as_of):
    """Team annotations (ASM-021): [{team: manager id, kind, reason, author, date}]. An annotation explains a team's
    finding; it never changes a metric or a status, and every one is listed in the results so none hides a finding."""
    ids = {r["id"] for r in rows}
    out = {}
    for a in annotations or []:
        miss = [k for k in ("team", "kind", "reason", "author", "date") if not str(a.get(k) or "").strip()]
        if miss:
            raise ValueError(f"annotation {a.get('team')!r} needs {', '.join(miss)}")
        if a["kind"] not in ANNOTATION_KINDS:
            raise ValueError(f"annotation kind must be one of {sorted(ANNOTATION_KINDS)}, not {a['kind']!r}")
        import datetime
        if datetime.date.fromisoformat(a["date"]).isoformat() > as_of:
            raise ValueError(f"annotation for {a['team']!r} is dated {a['date']}, after the snapshot {as_of}")
        if a["team"] not in ids:
            raise ValueError(f"annotation team {a['team']!r} is not in the extract")
        lead = next(r for r in rows if r["id"] == a["team"])
        if not (lead.get("span") or lead.get("project_span")):
            raise ValueError(f"annotation team {a['team']!r} leads nobody (no line or project span)")
        text = f"{a['author']} {a['reason']}"
        if any(re.search(rf"\b{re.escape(i)}\b", text) for i in ids):
            raise ValueError(f"annotation for {a['team']!r}: author and reason may not name a worker id; give the author as a role")
        if len(a["reason"].strip()) < 15:
            raise ValueError(f"annotation for {a['team']!r} needs a reason of at least 15 characters")
        if a["team"] in out:
            raise ValueError(f"team {a['team']!r} has more than one annotation")
        out[a["team"]] = {k: a[k].strip() for k in ("team", "kind", "reason", "author", "date")}
    return out


def _attribution():
    p = pathlib.Path(__file__).resolve().parent / "attribution" / "roles.json"
    return json.loads(p.read_text(encoding="utf-8"))["entries"] if p.exists() else {}


def pack_min_cohort(pack):
    """The pack's minimum cohort: `min_cohort` if set, never below MIN_COHORT."""
    k = pack.get("min_cohort", MIN_COHORT)
    if isinstance(k, bool) or not isinstance(k, int) or k < MIN_COHORT:
        raise ValueError(f"{pack.get('pack')}: min_cohort must be a whole number of at least {MIN_COHORT}")
    return k


def is_special(chk):
    """True when a check reads special-category data (the pay equity builtins, or SQL naming such a field)."""
    if chk.get("builtin") in ("headline_gap", "category_gaps", "adjusted_gap"):
        return True
    return any(chk.get(k) and _SPECIAL_SQL.search(chk[k]) for k in ("metric_sql", "detail_sql", "evidence_sql", "beside_sql"))


def definition_hash(chk):
    """What changes a figure: SQL, builtin and params (thresholds, controls). Wording does not count."""
    keep = {k: chk.get(k) for k in ("metric_sql", "detail_sql", "evidence_sql", "builtin", "params")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:16]


def _cell(d):
    """A group row's label: its first column (the GROUP BY key, a number for layers and levels) and its text values."""
    first = next(iter(d.items()))
    return json.dumps([[first[0], str(first[1])]] + sorted([k, v] for k, v in d.items() if isinstance(v, str)))


def _tag(label):
    """How the privacy record names a hidden group: a short hash of its label, never its size."""
    return hashlib.sha256(label.encode()).hexdigest()[:12]


def _log(log, chk, reason, groups=None):
    entry = {"check": chk["id"], "reason": reason}
    if groups is not None:
        entry["groups"] = groups
    log.append(entry)
    PRIVACY_LOG.info("suppressed %s: %s%s", chk["id"], reason, f" ({groups} groups)" if groups is not None else "")


def _withhold(res, note):
    res.update(metric=None, status="not_assessable", detail=[], note=note)
    for k in ("signed_metric", "evidence", "evidence_detail", "evidence_count", "beside", "attribution"):
        res.pop(k, None)
    return res


def run_check(db, chk, as_of, salt=None, annotations=None, min_cohort=MIN_COHORT, prior=None, log=None):
    """min_cohort: the pack's (pack_min_cohort). prior: this check's entry in an earlier run's privacy record
    (run_pack's `privacy.checks`). log: a list that collects suppression entries (no values)."""
    salt = salt or secrets.token_hex(16)
    log = [] if log is None else log
    if min_cohort < MIN_COHORT:
        raise ValueError(f"{chk['id']}: min_cohort may not be below {MIN_COHORT}")
    for k in ("metric_sql", "detail_sql", "beside_sql"):
        if chk.get(k) and RISKY_SQL.search(chk[k]):
            raise ValueError(f"{chk['id']}: {k} lists members or one person's pay")
    if chk.get("evidence_sql") and _SPECIAL_SQL.search(chk["evidence_sql"]):
        raise ValueError(f"{chk['id']}: evidence_sql reads a special-category field; group by it in an aggregate instead")
    level = chk["output_level"]
    if level not in LEVELS:
        raise ValueError(f"{chk['id']}: output_level must be one of {LEVELS}")
    res = {"id": chk["id"], "pack": chk["pack"], "title": chk["title"], "catalogue_ref": chk.get("catalogue_ref"),
           "output_level": level, "basis": chk["basis"], "basis_ref": chk.get("basis_ref"), "question": chk.get("question"),
           "why_it_matters": chk.get("why_it_matters"), "fix_hint": chk.get("fix_hint"),
           "green_max": chk["green_max"], "amber_max": chk["amber_max"], "unit": chk.get("unit")}
    if "builtin" in chk:
        out = BUILTINS[chk["builtin"]](db, dict(chk.get("params", {}), as_of=as_of, min_cohort=min_cohort))
    else:
        row = db.execute(chk["metric_sql"]).fetchone()
        out = {"metric": row["metric"], "population": row["population"]}
        if chk.get("detail_sql"):
            out["detail"] = [dict(r) for r in db.execute(chk["detail_sql"])]
        if chk.get("evidence_sql"):
            ev = [dict(r) for r in db.execute(chk["evidence_sql"])]
            if any(SPECIAL_CATEGORY & set(r) for r in ev):
                raise ValueError(f"{chk['id']}: evidence rows may not carry special-category fields")
            out["evidence_ids"] = [r["id"] for r in ev]
            out["evidence_rows"] = ev
    metric = out.get("metric")
    if isinstance(metric, float):
        metric = round(metric, 4)
    detail = out.get("detail", [])
    evidence = sorted(_hash(i, salt) for i in out.get("evidence_ids", []))
    ids = {r[0] for r in db.execute("SELECT id FROM worker")}
    for d in detail:  # every level: group rows with n, or population-wide measure rows, nothing else
        bad = FORBIDDEN_DETAIL & set(d)
        if bad or not ({"n", "measure", "field"} & set(d)) or any(v in ids for v in d.values() if isinstance(v, str)):
            raise ValueError(f"{chk['id']}: detail rows need an n (group size) or a measure/field label and may not "
                             f"carry worker ids or {sorted(bad) or 'id, pay or rating columns'}")
    grouped = sorted((d for d in detail if "n" in d), key=lambda d: d["n"] or 0)
    small = [d for d in grouped if (d["n"] or 0) < min_cohort]
    if small:
        _log(log, chk, f"group under the minimum cohort ({min_cohort})", len(small))
    guarded = []
    if prior:  # differencing: a group whose size moved by 1 to min_cohort - 1 since the earlier run
        was, hidden = prior.get("cells", {}), set(prior.get("hidden", []))
        moved = [d for d in grouped if not any(d is x for x in small) and _cell(d) in was
                 and 0 < abs((d["n"] or 0) - was[_cell(d)]) < min_cohort]
        if moved:
            _log(log, chk, "group size moved by less than the minimum cohort since the earlier run", len(moved))
        kept = [d for d in grouped if not any(d is x for x in small + moved) and _tag(_cell(d)) in hidden]
        if kept:  # a group hidden before stays hidden, or the earlier run's complement would give it away
            _log(log, chk, "group hidden in the earlier run stays hidden", len(kept))
        guarded = moved + kept
        small += guarded
    rest = [d for d in grouped if not any(d is x for x in small)]
    before = len(small)
    while small and sum(d["n"] or 0 for d in small) < min_cohort and rest:
        small.append(rest.pop(0))  # secondary suppression
    if len(small) > before:
        _log(log, chk, "secondary suppression (the suppressed groups held too few people together)", len(small) - before)
    detail = [d for d in detail if not any(d is x for x in small)]
    if out.get("suppressed"):
        _log(log, chk, f"category under the minimum cohort ({min_cohort}) of each gender", out["suppressed"])
    if small or out.get("suppressed"):
        res["suppressed_groups"] = len(small) + out.get("suppressed", 0)
    res.update(metric=metric, population=out.get("population"), status=_status(metric, chk), detail=detail)
    if guarded:  # the metric still counts the guarded groups: recompute it from what is left, or withhold it
        if chk.get("builtin") == "category_gaps":
            left = [d for d in detail if "at_or_over_trigger" in d]
            res.update(metric=sum(d["at_or_over_trigger"] for d in left) if left else None, population=len(left))
            res["status"] = _status(res["metric"], chk)
        else:
            res.update(metric=None, status="not_assessable",
                       note="figure withheld: it counts groups hidden to stop the runs being subtracted")
            res.pop("signed_metric", None)
            out.pop("signed_metric", None)
    if level == "restricted":
        res["evidence"] = evidence
        extra = [{k: v for k, v in r.items() if k != "id"} for r in out.get("evidence_rows", [])]
        if any(extra):  # e.g. span and project span beside each hashed manager (ASM-021)
            res["evidence_detail"] = sorted(({"worker": _hash(r["id"], salt), **x} for r, x in zip(out["evidence_rows"], extra)),
                                            key=lambda d: d["worker"])
    elif evidence:
        res["evidence_count"] = len(evidence)  # ids are never shown above restricted level
    if out.get("signed_metric") is not None:
        res["signed_metric"] = out["signed_metric"]
    if out.get("note"):
        res["note"] = out["note"]
    if chk.get("beside_sql"):  # project span beside line span (ASM-021)
        if db.execute("SELECT COUNT(project_span) FROM worker").fetchone()[0]:
            res["beside"] = [dict(r) for r in db.execute(chk["beside_sql"]) if r["value"] is not None]
        else:
            res["beside_note"] = NO_PROJECT_SPAN
    if annotations:
        hit = sorted(set(out.get("evidence_ids", [])) & set(annotations))
        if hit:
            res["annotations"] = [dict({k: v for k, v in annotations[t].items() if k != "team"},
                                       **({"team": _hash(t, salt)} if level == "restricted" else {}))
                                  for t in hit]
            res["annotated"] = len(hit)  # still counted in the metric: an annotation explains, it never excuses
            res["_teams"] = hit  # popped by run_pack
    if chk.get("attribute_fields"):  # who can fix each gap (ASM-021), from the map's chain
        roles = _attribution()
        res["attribution"] = [dict({"field": d["field"], "missing": d.get("missing")}, **roles.get(d["field"], {
            "roles": [], "basis": "unknown", "note": "no map row names who can edit this field"}))
            for d in detail if "field" in d and (d.get("missing") or 0) > 0]
    special = is_special(chk)
    people = res.get("population") if chk.get("builtin") != "category_gaps" else None  # that one counts categories
    if special and res["metric"] is not None and 0 < (people or 0) < min_cohort:
        _withhold(res, f"fewer than {min_cohort} people")
        _log(log, chk, f"population under the minimum cohort ({min_cohort})")
    withheld = False
    if prior:
        pop, was = people, prior.get("population")
        if prior.get("definition") not in (None, definition_hash(chk)):
            _withhold(res, "withheld: the check's definition changed since the earlier run (a threshold or a "
                           "control), so the two runs could be subtracted; start a new reporting cycle")
            _log(log, chk, "definition changed since the earlier run")
            withheld = True
        elif pop is not None and was is not None and 0 < abs(pop - was) < min_cohort:
            _withhold(res, "withheld: the population moved by fewer than the minimum cohort since the earlier run, "
                           "so the two runs could be subtracted")
            _log(log, chk, "population moved by less than the minimum cohort since the earlier run")
            withheld = True
    if withheld:  # nothing new was released, so the next run is compared with the last release
        res["_privacy"] = prior
    else:
        hidden = set((prior or {}).get("hidden", [])) | {_tag(_cell(d)) for d in small}
        res["_privacy"] = {"definition": definition_hash(chk), "population": people,
                           "cells": {_cell(d): d["n"] for d in res["detail"] if "n" in d and d["n"] is not None},
                           "hidden": sorted(hidden)}
    if chk.get("detail_sql") and _SPECIAL_SQL.search(chk["detail_sql"]):
        res["grouped_by_special_category"] = True  # for_prompt drops these group rows
    return res


def privacy_digest(res):
    """Names one run's privacy record, so a later run (and a diff, ASM-012) can say exactly which run it was
    guarded against."""
    return hashlib.sha256(json.dumps(res["privacy"], sort_keys=True).encode()).hexdigest()[:16]


def run_pack(pack, rows, as_of, salt=None, annotations=None, answers=None, prior=None, extra=None):
    """salt keys the evidence hashes. Leave it out for a fresh random salt per run (hashes match within one run
    only); keep it privately if restricted evidence must be traced back to workers later. annotations: see
    load_annotations. answers: the guided interview (ASM-014, interview/interview.py); it skips checks that do not
    apply and weights the ranking, and is stored in the results. prior: an earlier run's results for the same pack
    and organisation; checks and groups that could be subtracted from it are withheld (ASM-003). extra: the event and
    transaction tables (EXTRA, ASM-011) as {table: rows}."""
    rows = derive(normalise(rows))
    anns = load_annotations(annotations, rows, as_of)
    pack, iv = interview.apply(pack, answers, has_project_span=any(r.get("project_span") is not None for r in rows))
    db = load_extra(load(rows), extra, as_of)
    salt = salt or secrets.token_hex(16)
    k = pack_min_cohort(pack)
    if prior is not None and (prior.get("pack") != pack["pack"] or "privacy" not in prior):
        raise ValueError("prior must be an earlier run of the same pack, with its privacy record")
    before = (prior or {}).get("privacy", {}).get("checks", {})
    log = []
    res = {"pack": pack["pack"], "as_of": as_of, "population": len(rows),
           "results": [run_check(db, c, as_of, salt, anns, k, before.get(c["id"]), log) for c in pack["checks"]]}
    res["privacy"] = {"min_cohort": k, "compared_with": prior.get("as_of") if prior else None,
                      "prior_digest": privacy_digest(prior) if prior else None,
                      "checks": {r["id"]: r.pop("_privacy") for r in res["results"]}}
    res["suppression_log"] = log
    found = defaultdict(list)
    for r in res["results"]:
        for t in r.pop("_teams", []):
            found[t].append(r["id"])
    if anns:  # every annotation is listed, matched to a finding or not, so none can hide one unnoticed
        res["annotated_teams"] = sorted((dict({k: v for k, v in a.items() if k != "team"}, findings=found.get(t, []))
                                         for t, a in anns.items()), key=lambda a: (a["date"], a["kind"], a["reason"]))
    res["annotations_digest"] = annotations_digest(anns)
    if iv:
        res["interview"] = iv
    return library.annotate(res, library.load(), org_size=len(rows))  # ASM-007: version, citation, size fit


PROMPT_DROP = {"evidence", "evidence_detail", "evidence_count", "annotations", "attribution"}


def for_prompt(res):
    """The only shape of results that may go into a model prompt: findings and aggregates, with no evidence, no
    hashes, no special-category keys and no privacy record."""
    out = {k: v for k, v in res.items() if k in ("pack", "as_of", "population", "suppression_log")}
    out["results"] = []
    for r in res["results"]:
        r = {k: v for k, v in r.items() if k not in PROMPT_DROP and k not in SPECIAL_CATEGORY}
        if r.pop("grouped_by_special_category", False):
            r["detail"] = []  # its group labels are special-category values
            r["note"] = "; ".join(x for x in (r.get("note"), "group rows by a special-category field are not shown") if x)
        r["detail"] = [{k: v for k, v in d.items() if k not in SPECIAL_CATEGORY} for d in r.get("detail", [])]
        out["results"].append(r)
    return out


def read_tsv(path):
    import csv
    aliases = {"base_pay_usd": "base_pay"}  # extracts may name the currency; the engine compares within one extract
    with open(path, newline="") as f:
        return [{aliases.get(k, k): v for k, v in r.items()} for r in csv.DictReader(f, delimiter="\t")]


if __name__ == "__main__":
    # usage: engine.py packs/people.json extract.tsv [as_of] [annotations.json or -] [answers.json]
    pack = json.load(open(sys.argv[1]))
    as_of = sys.argv[3] if len(sys.argv) > 3 else "2026-12-01"
    anns = json.load(open(sys.argv[4])) if len(sys.argv) > 4 and sys.argv[4] != "-" else None
    ans = json.load(open(sys.argv[5])) if len(sys.argv) > 5 else None
    json.dump(run_pack(pack, read_tsv(sys.argv[2]), as_of, annotations=anns, answers=ans), sys.stdout, indent=1)
