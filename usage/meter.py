"""Daily credit meter and spike alerts (USE-013).

    meter.daily(cap, model, contract) -> credits per day per meter for the last `days` days, month-on-month change
        per meter, and alert rows when a meter jumps.

Sources (both kept by the daily snapshots, USE-006): countOfAllAgentSessionsByDay (one session = one unit of the
agent's meter) and allIntegrationEvents (runs x calls per run, at the API meter, gross before the allowance). Calls
per run come from the API forecast's calibration against Workday's API Activity Report; without it, API credits are
left out and the notes say so. Alert rows use the tenant timeline ledger's shape (op "alert", domain "usage") and
name the meter, the source and the rows behind the day, so the timeline can show them.
"""
from __future__ import annotations

import datetime as dt
import statistics
from collections import defaultdict

from usage import credits
from usage.model import INTEGRATION_BP, LEVERS, _d, _num, rows


def _day(v) -> str | None:
    return v[:10] if isinstance(v, str) and len(v) >= 10 and v[4] == "-" else None


def daily(cap: dict, model: dict, contract: dict | None = None) -> dict:
    contract = contract or {}
    cfg = LEVERS["credit_meter"]
    end = dt.date.fromisoformat((cap.get("captured_at") or dt.date.today().isoformat())[:10]) - dt.timedelta(days=1)
    days = [(end - dt.timedelta(days=i)).isoformat() for i in range(cfg["days"] - 1, -1, -1)]
    dset = set(days)
    units: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))  # (meter, label) -> day -> units
    source_rows: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    src_of: dict[tuple[str, str], str] = {}
    notes = []
    overrides = contract.get("agent_meters") or {}
    unmapped = set()
    for r in rows(cap, "countOfAllAgentSessionsByDay"):
        d = _day(r.get("agentSessionStartDate") or r.get("agentSessionStartTime"))
        if d not in dset:
            continue
        agent = _d(r.get("agent")) or "?"
        mid = credits.meter_for(agent, overrides)
        if not mid:
            unmapped.add(agent)
            continue
        k = (mid, agent)
        units[k][d] += _num(r.get("countOfAgentSessions")) if "countOfAgentSessions" in r else 1
        source_rows[k][d] += 1
        src_of[k] = "countOfAllAgentSessionsByDay"
    cf = model["api"].get("calls_forecast") or {}
    per_unit = cf.get("calls_per_proxy_unit")
    if per_unit and "api_requests" in credits.METERS:
        # the same proxy the forecast was calibrated on: integration runs, or integration process events
        k = ("api_requests", "Integration API calls")
        if "integration runs" in (model["api"].get("proxy_label") or ""):
            src, it = "allIntegrationEvents", ((_day(r.get("actualStartDateAndTime")), r) for r in rows(cap, "allIntegrationEvents"))
        else:
            src = "businessProcessTransactions"
            it = ((_day(r.get("dateAndTimeInitiated")), r) for r in rows(cap, src) if _d(r.get("businessProcessType")) == INTEGRATION_BP)
        for d, _ in it:
            if d in dset:
                units[k][d] += per_unit
                source_rows[k][d] += 1
        src_of[k] = src
    else:
        notes.append("API calls are not on the daily meter: the forecast is not calibrated per integration run (needs API Activity Report months and integration events).")
    if unmapped:
        notes.append("Agents with no meter on the rate card are not metered: " + ", ".join(sorted(unmapped)) + ".")
    meters = []
    alerts = []
    for k in sorted(units):
        mid, label = k
        series = [round(credits.credits_for(mid, units[k].get(d, 0)), 2) for d in days]
        meters.append({"meter": mid, "label": label, "meter_label": credits.METERS[mid]["meter"], "source": src_of[k], "credits": series})
        first = next((i for i, v in enumerate(series) if v), len(series))
        for i, d in enumerate(days):
            base = series[max(first, i - cfg["baseline_days"]):i]  # only days since the meter started counting
            if len(base) < cfg["min_baseline_days"]:
                continue
            med = statistics.median(base)
            v = series[i]
            if v >= cfg["spike_ratio"] * med and v - med >= cfg["min_jump_credits"]:
                alerts.append({"op": "alert", "domain": "usage", "at": d, "meter": mid, "source": src_of[k],
                               "label": f"{label} ({credits.METERS[mid]['meter']}): {v:,.0f} credits on {d} against a usual {med:,.0f}",
                               "credits": v, "baseline": med, "rows": source_rows[k].get(d, 0),
                               "row_filter": {"date": d, **({"agent": label} if mid != "api_requests" else {})}})
    total = [round(sum(m["credits"][i] for m in meters), 2) for i in range(len(days))]
    # month-on-month: last two full months inside the window
    months = sorted({d[:7] for d in days})
    full = [m for m in months if m + "-01" >= days[0] and (m < end.isoformat()[:7] or (end + dt.timedelta(days=1)).day == 1)]
    mom = []
    if len(full) >= 2:
        a, b = full[-2], full[-1]
        for m in meters:
            pa = sum(v for d, v in zip(days, m["credits"]) if d.startswith(a))
            pb = sum(v for d, v in zip(days, m["credits"]) if d.startswith(b))
            mom.append({"label": m["label"], "meter": m["meter"], "from": a, "to": b, "before": round(pa), "after": round(pb),
                        "change": round((pb - pa) / pa, 3) if pa else None})
    return {"days": days, "meters": meters, "total": total, "alerts": sorted(alerts, key=lambda x: (x["at"], x["meter"])),
            "month_on_month": mom, "notes": notes, "basis": "heuristic", "gross_note": "API credits here are gross: the yearly allowance is not taken off day by day.",
            "illustrative": bool(credits.CARD.get("illustrative")), "rate_card": credits.CARD["version"]}
