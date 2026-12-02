"""Flex Credit forecast and burn-down (USE-009), from the usage model and a Flex Credits rate card.

Workday's rate card is kept private (Phill, 2026-12-02): pass it with --ratecard or the USAGE_RATECARD environment
variable. Without one, usage/ratecard.example.json (illustrative numbers, not Workday's) is used and the page says so.

    credits.plan(model, contract) -> monthly credits by meter (point, low, high), cumulative use against the pool,
                                     the month the pool runs out, alerts at 50/80/100%, and money when a price is given.

contract (all optional, from the customer's order form; private): pool_credits (yearly pool), api_allowance_calls
(yearly API calls included before credits are used), price_per_credit, currency, agent_meters ({agent name: meter id}).
Without api_allowance_calls the third-party band in levers.json is used and marked as such.
Agent use is forecast flat from the last 3 months of agent sessions and agent-started processes, +-50%, and counted
one session or event per meter unit: a heuristic until Workday's Platform Consumption Console figures are captured.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "usage/ratecard.example.json"
ALERTS = (0.5, 0.8, 1.0)
CARD: dict = {}
METERS: dict = {}


def load_card(path: str | Path | None = None) -> dict:
    """Load the rate card: the given path, else $USAGE_RATECARD, else the illustrative example."""
    import os
    global CARD, METERS
    src = Path(path or os.environ.get("USAGE_RATECARD") or EXAMPLE)
    CARD = json.loads(src.read_text())
    METERS = {m["id"]: m for m in CARD["meters"]}
    return CARD


load_card()


def meter_for(agent: str, overrides: dict) -> str | None:
    if agent in overrides:
        mid = overrides[agent]
        if mid not in METERS:
            raise ValueError(f"agent_meters: {agent!r} maps to {mid!r}, which is not a meter on rate card {CARD['version']}")
        return mid
    for hint, mid in CARD.get("agent_meter_hints", {}).items():
        if hint != "about" and hint.lower() in (agent or "").lower():
            return mid
    return None


def credits_for(meter_id: str, units: float) -> float:
    m = METERS[meter_id]
    return units / m["per"] * m["credits"]


def agent_monthly(model: dict) -> dict[str, Counter]:
    """Agent units per month: agent sessions where captured, else agent-started business process events."""
    ai = model["ai"]
    months = ai["months"]
    out: dict[str, Counter] = defaultdict(Counter)
    for agent, by_month in (ai.get("agent_sessions_by_agent") or {}).items():
        out[agent].update(by_month)
    for agent, by_month in (ai.get("agent_events_by_month") or {}).items():
        if agent not in out:
            out[agent].update(by_month)
    return {a: Counter({m: c[m] for m in months if c.get(m)}) for a, c in out.items()}


def plan(model: dict, contract: dict | None = None) -> dict:
    contract = contract or {}
    api = model["api"]
    cf = api.get("calls_forecast")
    months = (cf or api["proxy_forecast"])["months"]
    if not months:
        from usage.model import last_full_month, months_back
        y, m = map(int, last_full_month(model.get("captured_at")).split("-"))
        months = months_back(f"{y + 1:04d}-{m:02d}", 12)
    lines = []
    notes = []
    # 1. API calls: the allowance first, then the api_requests meter.
    allowance = contract.get("api_allowance_calls")
    allowance_basis = "contract"
    if allowance is None and api.get("entitlement"):
        allowance, allowance_basis = api["entitlement"]["calls"], "third_party"
    if cf and "api_requests" not in METERS:
        notes.append(f"Rate card {CARD['version']} has no API meter, so API calls are not priced.")
    elif cf:
        # monthly low/high: scale the point by the yearly range (the monthly shape is the point's)
        lo_k = cf["total_low"] / cf["total"] if cf["total"] else 1
        hi_k = cf["total_high"] / cf["total"] if cf["total"] else 1
        calls = {"point": cf["point"], "low": [p * lo_k for p in cf["point"]], "high": [p * hi_k for p in cf["point"]]}
        api_cr = {}
        for k, vals in calls.items():
            left, out = (allowance or 0), []
            for v in vals:
                over = max(v - left, 0)
                left = max(left - v, 0)
                out.append(round(credits_for("api_requests", over)))
            api_cr[k] = out
        lines.append({"meter": "api_requests", "label": "API calls above the allowance", "basis": f"forecast; allowance {allowance_basis}",
                      "units": [round(v) for v in calls["point"]], **api_cr,
                      "gross_credits_year": round(credits_for("api_requests", cf["total"]))})
        if allowance is None:
            notes.append("No API allowance known (no order form, no headcount), so every forecast call is charged.")
    else:
        notes.append("API calls are not in the plan: Workday's API Activity Report has no months in this capture, so calls cannot be converted to credits yet.")
    # 2. Agents: flat forecast from the last 3 months, +-50%.
    overrides = contract.get("agent_meters") or {}
    unmapped = []
    for agent, by_month in sorted(agent_monthly(model).items()):
        mid = meter_for(agent, overrides)
        recent = [by_month.get(m, 0) for m in model["ai"]["months"][-3:]]
        level = sum(recent) / 3
        if not mid:
            unmapped.append({"agent": agent, "units_per_month": round(level, 1)})
            continue
        pt = credits_for(mid, level)
        lines.append({"meter": mid, "label": f"{agent} ({METERS[mid]['meter']})", "basis": "heuristic: one session or agent event = one meter unit, flat from last 3 months, +-50%",
                      "units": [round(level)] * len(months), "point": [round(pt)] * len(months),
                      "low": [round(pt * 0.5)] * len(months), "high": [round(pt * 1.5)] * len(months)})
    if unmapped:
        notes.append("Agents with no meter on the rate card (map them with agent_meters in the contract file): "
                     + ", ".join(f"{u['agent']} (~{u['units_per_month']}/month)" for u in unmapped) + ".")
    total = {k: [sum(l[k][i] for l in lines) for i in range(len(months))] for k in ("point", "low", "high")}
    cum = {k: [sum(v[:i + 1]) for i in range(len(v))] for k, v in total.items()}
    pool = contract.get("pool_credits")
    alerts, runout = [], {}
    if pool:
        for k in ("point", "high"):
            hit = next((months[i] for i, c in enumerate(cum[k]) if c >= pool), None)
            runout[k] = hit
        for t in ALERTS:
            for k in ("point", "high"):
                m = next((months[i] for i, c in enumerate(cum[k]) if c >= t * pool), None)
                if m:
                    alerts.append({"threshold": t, "case": k, "month": m,
                                   "status": "critical" if t >= 1 else ("serious" if t >= 0.8 else "warning")})
    else:
        notes.append("No credit pool given (pass pool_credits from the order form), so there is no burn-down or run-out date.")
    price = contract.get("price_per_credit")
    money = ({"currency": contract.get("currency", ""), "year_point": round(cum["point"][-1] * price, 2) if months else 0,
              "year_low": round(cum["low"][-1] * price, 2) if months else 0, "year_high": round(cum["high"][-1] * price, 2) if months else 0}
             if price else None)
    api_m = METERS.get("api_requests") or {}
    return {"rate_card": {"version": CARD["version"], "updated": CARD.get("updated", ""), "source": CARD["source"],
                          "illustrative": bool(CARD.get("illustrative")), "api_rate": [api_m.get("credits"), api_m.get("per")]},
            "months": months, "lines": lines, "total": total, "cumulative": cum,
            "year": {k: (cum[k][-1] if months else 0) for k in cum}, "pool": pool,
            "remaining_end": {k: (pool - cum[k][-1]) for k in cum} if pool and months else None,
            "runout": runout, "alerts": sorted(alerts, key=lambda a: (a["month"], a["threshold"])), "money": money,
            "api_allowance": {"calls": allowance, "basis": allowance_basis if allowance is not None else None}, "unmapped_agents": unmapped, "notes": notes}
