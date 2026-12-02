"""Module usage, AI usage and API volume model (USE), from a capture.

A capture is a dict with one key per Workday source alias (see usage/sources.json), each {"rows": [...]}, plus
"captured_at" and "synthetic". usage/collect.py builds one from the private store. This module never fetches.

Four parts:
  heat_map()     functional areas the customer has (switched on or not) against business process events per month
  proposals()    rules from usage/levers.json turned into found / why / todo with a value range and its basis
  ai_usage()     base (people) vs automatic vs agent-initiated work, agents switched on, AI switches
  api_usage()    integration runs and API sign-ons per month and client, Workday's API Activity Report when present,
                 and a 12-month forecast with a range and seasonality
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEVERS = json.loads((ROOT / "usage/levers.json").read_text())
INTEGRATION_BP = "Integration Process Event"
API_AUTH = {"OAuth 2.0"}
API_ORIGIN = {"Web Services"}
AI_WORDS = re.compile(r"\b(AI|agent|agents|machine learning|ML|generative|Illuminate|Copilot|assistant|Skills Cloud|recommend)", re.I)


def rows(cap: dict, alias: str) -> list[dict]:
    return (cap.get(alias) or {}).get("rows", [])


def _d(v):
    if isinstance(v, dict):
        return v.get("descriptor")
    if isinstance(v, list):
        return ", ".join(str(_d(x)) for x in v if _d(x))
    return v


def month_of(ts) -> str | None:
    return ts[:7] if isinstance(ts, str) and len(ts) >= 7 and ts[4] == "-" else None


def months_back(last: str, n: int) -> list[str]:
    y, m = map(int, last.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    return out[::-1]


def last_full_month(captured_at: str | None) -> str:
    d = dt.date.fromisoformat((captured_at or dt.date.today().isoformat())[:10])
    first = d.replace(day=1) - dt.timedelta(days=1)
    return first.strftime("%Y-%m")


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------------------------- heat map
def bp_type_areas(cap: dict) -> dict[str, list[str]]:
    out = {}
    for r in rows(cap, "allBusinessProcessTypes"):
        name = _d(r.get("businessProcessType")) or r.get("displayID")
        if name:
            out[name] = [_d(a) for a in r.get("functionalAreaS") or [] if _d(a)]
    return out


def heat_map(cap: dict, n_months: int = 24) -> dict:
    last = last_full_month(cap.get("captured_at"))
    months = months_back(last, n_months)
    mset = set(months)
    areas_of = bp_type_areas(cap)
    counts: dict[str, Counter] = defaultdict(Counter)
    types_used: dict[str, Counter] = defaultdict(Counter)
    for r in rows(cap, "businessProcessTransactions"):
        m = month_of(r.get("dateAndTimeInitiated"))
        t = _d(r.get("businessProcessType"))
        if not m or not t:
            continue
        for a in areas_of.get(t) or ["(no functional area)"]:
            if m in mset:
                counts[a][m] += 1
                types_used[a][t] += 1
    has_types = Counter(a for t, al in areas_of.items() for a in al)
    metric_areas = Counter(r.get("area") for r in rows(cap, "allAppUsageMetricsForDataSource")
                           if any(_d(x) == "Workday Usage Metrics" for x in r.get("reportType") or []))
    out = []
    fa = rows(cap, "allFunctionalAreas")
    names = [r.get("functionalAreaName") or _d(r.get("instance1")) for r in fa]
    for r, name in zip(fa, names):
        series = [counts[name][m] for m in months]
        last12 = sum(series[-12:])
        recent = series[-LEVERS["thresholds"]["falling_recent_months"]:]
        prior = series[-12:-len(recent)] or [0]
        enabled = bool(r.get("functionalAreaIsEnabled"))
        prior_avg, recent_avg = sum(prior) / len(prior), sum(recent) / len(recent)
        if not enabled:
            state = "off"
        elif not has_types.get(name):
            state = "no_processes"
        elif last12 == 0:
            state = "idle"
        elif prior_avg >= 5 and recent_avg < LEVERS["thresholds"]["falling_ratio"] * prior_avg:
            state = "falling"
        else:
            state = "in_use"
        out.append({"area": name, "enabled": enabled, "status": r.get("statusMessage") or ("Active" if enabled else "Suspended"),
                    "description": (r.get("functionalAreaDescription") or "")[:400], "state": state, "series": series,
                    "events_12m": last12, "process_types": has_types.get(name, 0),
                    "types_used_12m": len([t for t in types_used[name]]),
                    "top_types": [t for t, _ in types_used[name].most_common(5)],
                    "usage_metrics_defined": metric_areas.get(name, 0)})
    # Processes whose type has no functional area still count, so the heat map does not hide work.
    for extra in sorted(set(counts) - set(names)):
        series = [counts[extra][m] for m in months]
        out.append({"area": extra, "enabled": None, "status": "Not in functional area list", "description": "", "state": "in_use" if sum(series[-12:]) else "idle",
                    "series": series, "events_12m": sum(series[-12:]), "process_types": has_types.get(extra, 0), "types_used_12m": len(types_used[extra]),
                    "top_types": [t for t, _ in types_used[extra].most_common(5)], "usage_metrics_defined": 0})
    order = {"in_use": 0, "falling": 1, "idle": 2, "no_processes": 3, "off": 4}
    out.sort(key=lambda a: (order[a["state"]], -a["events_12m"], a["area"]))
    return {"months": months, "areas": out, "summary": dict(Counter(a["state"] for a in out)),
            "features": feature_metrics(cap)}


def feature_metrics(cap: dict) -> dict:
    """Workday's own 'Uses <feature>' metrics: the definitions (what can be measured) and values when the tenant has them."""
    defs = [r for r in rows(cap, "allAppUsageMetricsForDataSource")
            if any(_d(x) == "Workday Usage Metrics" for x in r.get("reportType") or []) and not r.get("isDeprecated")]
    by_area = defaultdict(list)
    for r in defs:
        by_area[r.get("area") or "Other"].append(r.get("name"))
    values = defaultdict(dict)
    for r in rows(cap, "workdayUsageMetrics"):
        name = _d(r.get("metric")) or r.get("name") or _d(r.get("instance1"))
        val = next((r[k] for k in ("value", "metricValue", "numericValue", "booleanValue", "count") if k in r), None)
        if name:
            values[name][r.get("metricDate", "")[:7]] = val
    return {"defined": len(defs), "areas": {a: sorted(set(n for n in v if n)) for a, v in sorted(by_area.items())},
            "values": {k: v for k, v in values.items()}, "has_values": bool(values)}


LAYER_RETENTION = {
    "allSystemAccountSignons": "Workday keeps sign-ons for about 30 days to 6 months; the daily snapshots keep them from the first snapshot on (USE-006).",
    "indexedReportRunHistory": "Workday keeps report run history for about 6 months; capture it monthly to keep a longer series.",
    "workdayUsageMetrics": "Monthly, one read per metricDate; Workday fills it in production tenants.",
}


def heat_layers(cap: dict, hm: dict) -> list[dict]:
    """Extra heat map rows (USE-008): people signing in, report runs, and Workday Usage Metrics per area, on the heat map's months.
    Each layer names its source and how long Workday keeps it."""
    months = hm["months"]
    mset = set(months)
    layers = []
    people: dict[str, set] = defaultdict(set)
    for r in rows(cap, "allSystemAccountSignons"):
        m = month_of(r.get("sign_OnTime"))
        if m not in mset or r.get("failedSignOn"):
            continue
        if _d(r.get("authenticationType")) in API_AUTH or _d(r.get("requestOriginator")) in API_ORIGIN:
            continue
        acct = _d(r.get("systemAccount1"))
        if acct:
            people[m].add(acct)
    if people:
        layers.append({"layer": "People signing in", "unit": "distinct accounts (API sign-ons left out)", "source": "allSystemAccountSignons",
                       "retention": LAYER_RETENTION["allSystemAccountSignons"], "series": [len(people[m]) for m in months],
                       "total_12m": len(set().union(*(people[m] for m in months[-12:])))})
    runs, reports = Counter(), defaultdict(set)
    for r in rows(cap, "indexedReportRunHistory"):
        m = month_of(r.get("startDateAndTime") or r.get("completedDateAndTime"))
        if m in mset:
            runs[m] += 1
            reports[m].add(_d(r.get("reportName")) or r.get("reportName") or "?")
    if runs:
        layers.append({"layer": "Report runs", "unit": "runs", "source": "indexedReportRunHistory",
                       "retention": LAYER_RETENTION["indexedReportRunHistory"], "series": [runs[m] for m in months],
                       "total_12m": sum(runs[m] for m in months[-12:])})
        layers.append({"layer": "Reports run", "unit": "distinct reports", "source": "indexedReportRunHistory",
                       "retention": LAYER_RETENTION["indexedReportRunHistory"], "series": [len(reports[m]) for m in months],
                       "total_12m": len(set().union(*(reports[m] for m in months[-12:])))})
    feats = feature_metrics(cap)
    if feats["has_values"]:
        area_of = {n: a for a, names in feats["areas"].items() for n in names}
        used: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
        for name, by_month in feats["values"].items():
            for m, v in by_month.items():
                if m in mset and v not in (None, False, 0, "0", "false", "False"):
                    used[area_of.get(name, "Other")][m].add(name)
        for a in sorted(used):
            layers.append({"layer": f"Usage metrics: {a}", "unit": "Workday Usage Metrics in use", "source": "workdayUsageMetrics",
                           "retention": LAYER_RETENTION["workdayUsageMetrics"], "series": [len(used[a][m]) for m in months],
                           "total_12m": len(set().union(*(used[a][m] for m in months[-12:])))})
    return layers


# --------------------------------------------------------------------------------------------- AI vs base
def ai_usage(cap: dict, n_months: int = 24) -> dict:
    months = months_back(last_full_month(cap.get("captured_at")), n_months)
    mset = set(months)
    split = {k: Counter() for k in ("person", "automatic", "agent")}
    by_agent = Counter()
    agent_events: dict[str, Counter] = defaultdict(Counter)
    for r in rows(cap, "businessProcessTransactions"):
        m = month_of(r.get("dateAndTimeInitiated"))
        if m not in mset or _d(r.get("businessProcessType")) == INTEGRATION_BP:
            continue
        agent = _d(r.get("initiatingAgent"))
        if agent:
            split["agent"][m] += 1
            by_agent[agent] += 1
            agent_events[agent][m] += 1
        elif r.get("automaticallyInitiated"):
            split["automatic"][m] += 1
        else:
            split["person"][m] += 1
    sessions = Counter()
    users = Counter()
    sessions_by_agent: dict[str, Counter] = defaultdict(Counter)
    for r in rows(cap, "countOfAllAgentSessionsByDay"):
        m = month_of(r.get("agentSessionStartDate") or r.get("agentSessionStartTime"))
        if m:
            n = int(_num(r.get("countOfAgentSessions"))) if "countOfAgentSessions" in r else 1
            sessions[m] += n
            sessions_by_agent[_d(r.get("agent")) or "?"][m] += n
            users[_d(r.get("agent"))] += int(_num(r.get("countOfUniqueUsers")))
    regs = {_d(r.get("agent")): r for r in rows(cap, "allAgentRegistrations")}
    agents = []
    for a in rows(cap, "allAgentDefinitions"):
        name = _d(a.get("agent"))
        reg = regs.get(name)
        agents.append({"agent": name, "built_by": _d(a.get("builtBy")) or "",
                       "status": "active" if reg and reg.get("agentActive") else ("registered" if reg else "available"),
                       "skills": len(a.get("skill") or [])})
    ts = (rows(cap, "tenantSetup") or [{}])[0]
    switches = [{"name": "AI quick tips", "on": not ts.get("userSuccessPlatformAIQuickTipsDisabled", False)} if ts else None,
                {"name": "Machine learning suggestions", "on": not ts.get("userSuccessPlatformMLSuggestionsDisabled", False)} if ts else None]
    adoption = [{"name": r.get("adoptionItemName") or _d(r.get("instance1")), "status": _d(r.get("adoptionItemStatus")),
                 "area": _d(r.get("adoptionItemFunctionalArea")), "ai": bool(AI_WORDS.search(str(r.get("adoptionItemName") or _d(r.get("instance1")) or "")))}
                for r in rows(cap, "allAdoptionItemsHistorical") or rows(cap, "allAdoptionItems")]
    tot = {k: sum(v.values()) for k, v in split.items()}
    last12 = {k: sum(split[k][m] for m in months[-12:]) for k in split}
    all12 = sum(last12.values()) or 1
    return {"months": months, "series": {k: [split[k][m] for m in months] for k in split}, "totals": tot,
            "share_12m": {k: round(v / all12, 4) for k, v in last12.items()}, "by_agent": dict(by_agent.most_common()),
            "agent_events_by_month": {a: dict(c) for a, c in agent_events.items()},
            "agent_sessions_by_agent": {a: dict(c) for a, c in sessions_by_agent.items()},
            "agent_sessions": [sessions[m] for m in months], "agent_users": dict(users), "agents": agents,
            "switches": [s for s in switches if s], "adoption": adoption}


# --------------------------------------------------------------------------------------------- API
def forecast(history: dict[str, float], start: str, horizon: int = 12, z: float = 1.2816) -> dict:
    """Forecast the `horizon` months after `start` (the last full month) from a monthly history.

    Seasonal index per calendar month (needs 24+ months; otherwise none), a linear trend on the last 12 de-seasonalised
    months, and an 80% range (z = 1.2816) from monthly noise and trend error, never narrower than the floor for the amount
    of history. A level shift (last 6 months under 30% of the 12 before) is reported, and the forecast starts from the
    recent level only. Returns the monthly points, the yearly total with low and high, the method and confidence.
    """
    months = sorted(k for k, v in history.items() if v is not None)
    if not months:
        return {"months": [], "point": [], "low": [], "high": [], "total": 0, "total_low": 0, "total_high": 0,
                "confidence": "none", "method": "no history", "notes": ["No history to forecast from."]}
    # fill gaps with zero between first and last month
    end = max(months[-1], start)  # months with no rows up to `start` are zero, not missing
    full = months_back(end, (int(end[:4]) - int(months[0][:4])) * 12 + int(end[5:]) - int(months[0][5:]) + 1)
    y = [float(history.get(m) or 0) for m in full]
    n, notes = len(y), []
    seasonal = {i: 1.0 for i in range(1, 13)}
    if n >= 24:
        ratios = defaultdict(list)
        for i in range(6, n - 6):
            window = y[i - 6:i + 6]
            base = sum(window) / 12
            if base > 0:
                ratios[int(full[i][5:])].append(y[i] / base)
        if len(ratios) == 12:
            raw = {k: sorted(v)[len(v) // 2] for k, v in ratios.items()}  # median: robust to one odd year
            mean = sum(raw.values()) / 12
            seasonal = {k: v / mean for k, v in raw.items()}
        else:
            notes.append("Not every calendar month has a full year either side, so no seasonal pattern was applied.")
    else:
        notes.append(f"Only {n} months of history; seasonality needs 24, so the forecast is flat plus trend.")
    d = [v / seasonal[int(m[5:])] if seasonal[int(m[5:])] else v for v, m in zip(y, full)]
    recent = d[-12:]
    shift = False
    if n >= 18 and sum(d[-12:-6]) > 0 and sum(d[-6:]) < 0.3 * sum(d[-18:-6]) / 2:
        shift = True
        recent = d[-6:]
        notes.append("Volume fell by more than 70% in the last six months, so the forecast starts from the recent level only. Check whether something was switched off or moved.")
    k = len(recent)
    xs = list(range(k))
    xbar, ybar = sum(xs) / k, sum(recent) / k
    sxx = sum((x - xbar) ** 2 for x in xs) or 1
    slope = sum((x - xbar) * (v - ybar) for x, v in zip(xs, recent)) / sxx if k >= 6 else 0.0
    resid = [v - (ybar + slope * (x - xbar)) for x, v in zip(xs, recent)]
    sigma = math.sqrt(sum(r * r for r in resid) / max(k - 2, 1)) if k > 2 else abs(ybar) * 0.5
    se_slope = sigma / math.sqrt(sxx)
    floor = 0.10 if (n >= 24 and not shift) else (0.20 if n >= 12 else 0.35)
    out_m, point, low, high = [], [], [], []
    y0, m0 = map(int, start.split("-"))
    y0, m0 = (y0 + 1, 1) if m0 == 12 else (y0, m0 + 1)  # first forecast month is the one after `start`
    for h in range(horizon):
        mm = (m0 - 1 + h) % 12 + 1
        yy = y0 + (m0 - 1 + h) // 12
        x = (k - 1) + 1 + h
        base = max(ybar + slope * (x - xbar), 0.0)
        s = seasonal[mm]
        p = base * s
        err = z * math.sqrt(sigma ** 2 + (se_slope * (x - xbar)) ** 2) * s
        err = max(err, floor * p)
        out_m.append(f"{yy:04d}-{mm:02d}")
        point.append(round(p, 1)); low.append(round(max(p - err, 0), 1)); high.append(round(p + err, 1))
    total = sum(point)
    # Yearly range: monthly errors are not independent (a level error repeats every month), so add half the summed
    # monthly widths to half the independent (root-sum-square) width; never narrower than the floor.
    widths = [h - p for h, p in zip(high, point)]
    yearly_err = 0.5 * sum(widths) + 0.5 * math.sqrt(sum(w * w for w in widths))
    yearly_err = max(yearly_err, floor * total)
    conf = "high" if (n >= 24 and not shift and floor <= 0.10) else ("medium" if n >= 12 and not shift else "low")
    trend_pct = (slope * 12 / ybar) if ybar else 0.0
    return {"months": out_m, "point": point, "low": low, "high": high, "total": round(total),
            "total_low": round(max(total - yearly_err, 0)), "total_high": round(total + yearly_err),
            "seasonal": {str(k): round(v, 3) for k, v in seasonal.items()}, "trend_per_year": round(trend_pct, 3),
            "history_months": n, "level_shift": shift, "confidence": conf, "range": "80%",
            "method": "seasonal index (median ratio to the centred 12-month mean) x linear trend on de-seasonalised months",
            "notes": notes}


def api_usage(cap: dict) -> dict:
    last = last_full_month(cap.get("captured_at"))
    # 1. Workday's own metered numbers (API Activity Report). Authoritative when present.
    auth = {}
    for r in rows(cap, "PCCActivityMonthlyTotalAPICount"):
        ym = str(r.get("yearMonth") or "")
        m = re.match(r"(\d{4})-?(\d{2})", ym)
        if m and f"{m[1]}-{m[2]}" <= last:  # the current month is partial
            auth[f"{m[1]}-{m[2]}"] = auth.get(f"{m[1]}-{m[2]}", 0) + _num(r.get("totalCount"))
    top_names = [{"rank": int(_num(r.get("rank"))), "api": r.get("APIName"), "transport": _d(r.get("transport")),
                  "requests": _num(r.get("requestCount"))} for r in rows(cap, "APIActivityReport_Top10APINames")]
    top_names.sort(key=lambda r: r["rank"] or 99)
    # 2. Integration runs per integration system per month (allIntegrationEvents), and the long BP history of them.
    per_int: dict[str, Counter] = defaultdict(Counter)
    items_int: dict[str, Counter] = defaultdict(Counter)
    errors: Counter = Counter()
    runs: Counter = Counter()
    for r in rows(cap, "allIntegrationEvents"):
        m = month_of(r.get("actualStartDateAndTime"))
        if not m or m > last:
            continue
        name = _d(r.get("integrationSystem")) or "(unnamed)"
        per_int[name][m] += 1
        items_int[name][m] += _num(r.get("itemsProcessed")) or _num(r.get("rowCount"))
        runs[name] += 1
        st = (_d(r.get("integrationEventStatus")) or "").lower()
        if "error" in st or "fail" in st:
            errors[name] += 1
    long_int = Counter()
    for r in rows(cap, "businessProcessTransactions"):
        if _d(r.get("businessProcessType")) == INTEGRATION_BP:
            m = month_of(r.get("dateAndTimeInitiated"))
            if m and m <= last:
                long_int[m] += 1
    # 3. API sign-ons per account per month (API clients and integration system users).
    so: dict[str, Counter] = defaultdict(Counter)
    for r in rows(cap, "allSystemAccountSignons"):
        m = month_of(r.get("sign_OnTime"))
        if not m or m > last or r.get("failedSignOn"):
            continue
        if _d(r.get("authenticationType")) in API_AUTH or _d(r.get("requestOriginator")) in API_ORIGIN:
            so[_d(r.get("systemAccount1")) or "?"][m] += 1
    wql = Counter()
    for r in rows(cap, "WQLRaaSUsage_Daily"):
        m = month_of(r.get("date"))
        if m:
            wql[m] += _num(r.get("totalExecutionCount"))
    int_total = Counter()
    for c in per_int.values():
        int_total.update(c)
    proxy = long_int if len(long_int) > len(int_total) else int_total
    proxy_label = ("integration process events (business process history)" if proxy is long_int else "integration runs (integration events)")
    proxy_fc = forecast(dict(proxy), last) if proxy else forecast({}, last)
    if auth:
        # Level from Workday's metered numbers, shape from the longest proxy: calls per proxy unit in the shared months.
        shared = [m for m in auth if proxy.get(m)]
        ratios = [auth[m] / proxy[m] for m in shared]
        ratio = None
        if ratios:
            ratio = sum(auth[m] for m in shared) / sum(proxy[m] for m in shared)
            cv = (math.sqrt(sum((r - ratio) ** 2 for r in ratios) / max(len(ratios) - 1, 1)) / ratio) if len(ratios) > 1 and ratio else 0.25
            spread = max(cv, 0.25 if len(ratios) < 3 else 0.10)
            calls = {"basis": "api_activity_report x proxy shape", "calls_per_proxy_unit": round(ratio, 2), "calibration_months": shared,
                     "months": proxy_fc["months"], "point": [round(p * ratio) for p in proxy_fc["point"]],
                     "total": round(proxy_fc["total"] * ratio),
                     "total_low": round(proxy_fc["total_low"] * ratio * (1 - spread)),
                     "total_high": round(proxy_fc["total_high"] * ratio * (1 + spread)),
                     "confidence": "medium" if len(shared) >= 3 and proxy_fc["confidence"] == "high" else "low"}
        else:
            fc = forecast(auth, last)
            calls = {"basis": "api_activity_report only", **{k: fc[k] for k in ("months", "point", "total", "total_low", "total_high", "confidence")}}
        if len(auth) >= 12:
            fc = forecast(auth, last)
            calls = {"basis": "api_activity_report (12+ months)", **{k: fc[k] for k in ("months", "point", "total", "total_low", "total_high", "confidence")},
                     **({"calls_per_proxy_unit": round(ratio, 2), "calibration_months": shared} if ratio else {})}
    else:
        calls = None
    headcount = cap.get("headcount") or len(rows(cap, "allActiveEmployees")) or None
    ent = entitlement(headcount)
    return {"authoritative": {m: auth[m] for m in sorted(auth)}, "top_api_names": top_names,
            "integrations": [{"name": n, "runs": runs[n], "errors": errors[n],
                              "error_share": round(errors[n] / runs[n], 3) if runs[n] else 0,
                              "monthly": dict(sorted(per_int[n].items())), "items": round(sum(items_int[n].values()))}
                             for n, _ in runs.most_common()],
            "integration_monthly": dict(sorted(int_total.items())), "long_integration_monthly": dict(sorted(long_int.items())),
            "api_signons": [{"account": a, "monthly": dict(sorted(c.items())), "total": sum(c.values())}
                            for a, c in sorted(so.items(), key=lambda kv: -sum(kv[1].values()))],
            "wql_raas_monthly": dict(sorted(wql.items())),
            "proxy_label": proxy_label, "proxy_forecast": proxy_fc, "calls_forecast": calls,
            "headcount": headcount, "entitlement": ent}


def entitlement(headcount) -> dict | None:
    e = LEVERS["api_entitlement"]
    if not headcount:
        return None
    for b in e["bands"]:
        if headcount >= b["min_employees"]:
            return {"calls": b["calls"], "band_min": b["min_employees"], "basis": e["basis"], "source": e["source"], "note": e["overage_note"]}
    return None


# --------------------------------------------------------------------------------------------- proposals
def process_volume(cap: dict, hm: dict) -> tuple[Counter, Counter]:
    """Events per business process type in the last 12 months, and how many of them were started automatically or by an agent."""
    months12 = set(hm["months"][-12:])
    per_type, auto_type = Counter(), Counter()
    for r in rows(cap, "businessProcessTransactions"):
        t = _d(r.get("businessProcessType"))
        if t == INTEGRATION_BP or month_of(r.get("dateAndTimeInitiated")) not in months12:
            continue
        per_type[t] += 1
        if r.get("automaticallyInitiated") or _d(r.get("initiatingAgent")):
            auto_type[t] += 1
    return per_type, auto_type


def proposals(cap: dict, hm: dict, ai: dict, api: dict, of: dict | None = None) -> list[dict]:
    from usage import orderform
    th, tv = LEVERS["thresholds"], LEVERS["time_value"]
    lev = {l["rule"]: l for l in LEVERS["levers"]}
    out = []

    def add(rule, found, status, value=None, evidence=None, subject=""):
        l = lev[rule]
        out.append({"id": l["id"], "rule": rule, "title": f"{l['title']}: {subject}" if subject else l["title"], "status": status,
                    "found": found, "why": l["why"], "todo": l["todo"], "value": value, "evidence": evidence or ""})

    idle = [a for a in hm["areas"] if a["state"] == "idle" and a["enabled"]]
    if idle:
        val = orderform.value(of, "idle")
        add("idle_area", f"{len(idle)} functional areas are switched on and have business process types, but no events in the last 12 months: "
            + ", ".join(f"{a['area']} ({a['process_types']} types)" for a in idle) + ".", "warning", val,
            "allFunctionalAreas, allBusinessProcessTypes, businessProcessTransactions", f"{len(idle)} areas")
    falling = [a for a in hm["areas"] if a["state"] == "falling"]
    if falling:
        add("falling_area", f"{len(falling)} areas fell to under a quarter of their usual monthly volume in the last 3 months: "
            + ", ".join(f"{a['area']} ({sum(a['series'][-3:])} vs {sum(a['series'][-12:-3])} in the 9 months before)" for a in falling) + ".",
            "warning", orderform.value(of, "falling") if of else {"basis": "not_priced", "reason": "Needs the cost of whatever replaced it, or the order form (--prices)."},
            "businessProcessTransactions", f"{len(falling)} areas")
    # manual volume per BP type, last 12 months
    per_type, auto_type = process_volume(cap, hm)
    hints = LEVERS["automation_hints"]
    for t, n in per_type.most_common():
        if n < th["manual_min_events_per_year"]:
            break
        share = auto_type[t] / n
        if share > th["manual_max_auto_share"]:
            continue
        manual = n - auto_type[t]
        lo = manual * tv["minutes_per_event"]["low"] / 60 * tv["cost_per_hour"]["low"]
        hi = manual * tv["minutes_per_event"]["high"] / 60 * tv["cost_per_hour"]["high"]
        add("manual_volume", f"{t}: {manual:,} of {n:,} events in the last 12 months were started by people ({share:.0%} automatic)."
            + (f" Feature to check: {hints[t]}." if t in hints else ""), "info",
            {"low": round(lo, -2), "high": round(hi, -2), "unit": f"{tv['currency']} of time per year", "basis": tv["basis"], "in_total": False,
             "formula": f"{manual} events x {tv['minutes_per_event']['low']}-{tv['minutes_per_event']['high']} min x {tv['cost_per_hour']['low']}-{tv['cost_per_hour']['high']} per hour"},
            "businessProcessTransactions", t)
    backlog = [x for x in ai["adoption"] if (x["status"] or "") in ("In Backlog", "On Roadmap")]
    if backlog:
        add("adoption_backlog", f"{len(backlog)} released features are in the adoption backlog or roadmap: "
            + "; ".join(f"{x['name']} ({x['status']})" for x in backlog[:8]) + ("..." if len(backlog) > 8 else ""), "info",
            {"basis": "not_priced", "reason": "Effort, not licence; value depends on the process each one changes."}, "allAdoptionItemsHistorical")
    avail = [a for a in ai["agents"] if a["status"] == "available" and "workday" in (a["built_by"] or "").lower()]
    if avail:
        add("agents_not_on", f"{len(avail)} Workday-built agents are available and not registered: " + ", ".join(a["agent"] for a in avail[:8])
            + ("..." if len(avail) > 8 else ""), "info", {"basis": "not_priced", "reason": "Agents consume Flex Credits per action; price a pilot first."},
            "allAgentDefinitions, allAgentRegistrations")
    cf, ent = api.get("calls_forecast"), api.get("entitlement")
    if cf and ent and cf["total_high"] > ent["calls"]:
        over_lo = max(cf["total_low"] - ent["calls"], 0)
        over_hi = cf["total_high"] - ent["calls"]
        k = LEVERS["api_entitlement"]["overage_credits_per_10000_calls"]
        add("api_over_entitlement", f"Forecast {cf['total_low']:,}-{cf['total_high']:,} API calls next year against an allowance of about {ent['calls']:,}" + (f" for {api['headcount']:,} employees." if api.get("headcount") else "."),
            "serious" if cf["total_low"] > ent["calls"] else "warning",
            {"low": math.ceil(over_lo / 10000) * k, "high": math.ceil(over_hi / 10000) * k, "unit": "Flex Credits per year", "basis": ent.get("basis", "third_party"), "in_total": False,
             "formula": f"calls above allowance / 10,000 x {k} credits"}, "PCCActivityMonthlyTotalAPICount, integration events")
    for i in api["integrations"]:
        if i["runs"] >= th["failing_integration_min_runs"] and i["error_share"] >= th["failing_integration_error_share"]:
            add("failing_integrations", f"{i['name']}: {i['errors']} of {i['runs']} runs ended in error ({i['error_share']:.0%}).", "warning",
                {"basis": "not_priced", "reason": "Needs support effort per failure."}, "allIntegrationEvents", i["name"])
    return out


def rollup(props: list[dict]) -> dict:
    tot_lo = tot_hi = left_lo = left_hi = 0.0
    for p in props:
        v = p.get("value") or {}
        if "low" not in v or "credits" in v.get("unit", "").lower():
            continue
        if v.get("in_total"):
            tot_lo += v["low"]; tot_hi += v["high"]
        else:
            left_lo += v["low"]; left_hi += v["high"]
    illus = any((p.get("value") or {}).get("basis") == "illustrative" and (p.get("value") or {}).get("in_total") for p in props)
    return {"in_total": [round(tot_lo), round(tot_hi)], "left_out": [round(left_lo), round(left_hi)], "illustrative": illus,
            "note": ("Only order-form prices count in the total" + (" (here an illustrative order form, not the customer's)" if illus else "")
                     + ". Heuristic time value and third-party credit estimates are shown but left out.")}


def build_model(cap: dict, prices: dict | None = None, contract: dict | None = None) -> dict:
    from usage import credits
    hm = heat_map(cap)
    ai = ai_usage(cap)
    api = api_usage(cap)
    if contract and contract.get("headcount"):
        api["headcount"] = contract["headcount"]
        api["entitlement"] = entitlement(contract["headcount"])
    if contract and contract.get("api_allowance_calls") is not None:
        api["entitlement"] = {**(api.get("entitlement") or {}), "calls": contract["api_allowance_calls"], "basis": "contract", "source": "customer order form"}
    from usage import orderform
    of = orderform.price(prices, hm)
    props = proposals(cap, hm, ai, api, of)
    out = {"captured_at": cap.get("captured_at"), "synthetic": bool(cap.get("synthetic")), "levers_version": LEVERS["version"],
            "heat_map": hm, "ai": ai, "api": api, "proposals": props, "rollup": rollup(props), "order_form": of}
    out["credits"] = credits.plan(out, contract)
    per_type, auto_type = process_volume(cap, hm)
    out["process_volume"] = {t: {"events": n, "auto": auto_type[t]} for t, n in per_type.most_common()}
    from usage import worth
    out["agent_worth"] = worth.assess(out, contract)
    from usage import apidiet
    out["api_diet"] = apidiet.assess(out, contract)
    from usage import meter
    out["credit_meter"] = meter.daily(cap, out, contract)
    out["heat_map"]["layers"] = heat_layers(cap, hm)
    from usage import renewal
    out["renewal"] = renewal.pack(out, contract)
    return out
