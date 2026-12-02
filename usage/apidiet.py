"""API diet (USE-011): which APIs and integrations use the calls, and how many credits fixing them would save.

    apidiet.assess(model, contract) -> top APIs (Workday's top 10 list) and integrations with their share of next year's
        forecast calls and gross credits, and fixes with a low-high saving in calls and in charged credits
        (the allowance comes off the total first, so a saving only lowers credits for calls above it).

Fixes (levers.json api_diet, heuristic): failing integrations (each failed run rerun once), and integrations that run
at least daily (change-only or event-driven loads save frequent_saving of their calls). Calls are shared out by runs
(Workday's top 10 API list is shown alongside, not used for the split). Rates come from the loaded rate card (Workday's is private).
"""
from __future__ import annotations

from usage import credits
from usage.model import LEVERS


def _charged(calls: float, allowance: float | None) -> float:
    if "api_requests" not in credits.METERS:
        return 0.0
    return credits.credits_for("api_requests", max(calls - (allowance or 0), 0))


def _hint(api: str) -> str:
    for k, v in LEVERS["api_diet"]["api_hints"].items():
        if k.lower() in (api or "").lower():
            return v
    return ""


def assess(model: dict, contract: dict | None = None) -> dict:
    contract = contract or {}
    cfg, th = LEVERS["api_diet"], LEVERS["thresholds"]
    api = model["api"]
    cf = api.get("calls_forecast")
    notes = []
    if not cf:
        return {"rows": [], "fixes": [], "apis": [], "total": None, "notes": [
            "No API Activity Report months in this capture, so integration calls cannot be priced yet. Integrations that fail or run often are still listed under proposals."]}
    allowance = (model.get("credits") or {}).get("api_allowance", {}).get("calls")
    year = {"point": cf["total"], "low": cf["total_low"], "high": cf["total_high"]}
    has_meter = "api_requests" in credits.METERS
    if not has_meter:
        notes.append(f"Rate card {credits.CARD['version']} has no API meter, so savings are in calls only.")
    # Top APIs: Workday's own request counts, shared out over next year's calls.
    top = api.get("top_api_names") or []
    top_total = sum(t["requests"] for t in top)
    apis = []
    for t in top:
        share = t["requests"] / top_total if top_total else 0
        apis.append({"api": t["api"], "transport": t["transport"], "share_of_top10": round(share, 3),
                     "hint": _hint(t["api"] or "")})
    # Integrations: last 12 months of runs, calls shared out by runs.
    months12 = sorted({m for i in api["integrations"] for m in i["monthly"]})[-12:]
    runs12 = {i["name"]: sum(i["monthly"].get(m, 0) for m in months12) for i in api["integrations"]}
    all_runs = sum(runs12.values())
    rows, fixes = [], []
    for i in api["integrations"]:
        r = runs12[i["name"]]
        if not r:
            continue
        share = r / all_runs
        calls = {k: v * share for k, v in year.items()}
        row = {"integration": i["name"], "runs_12m": r, "share": round(share, 3), "calls": {k: round(v) for k, v in calls.items()},
               "gross_credits": round(credits.credits_for("api_requests", calls["point"])) if has_meter else None,
               "error_share": i["error_share"]}
        rows.append(row)
        if i["runs"] >= th["failing_integration_min_runs"] and i["error_share"] >= th["failing_integration_error_share"]:
            # each failed run is rerun once: its share of calls is wasted
            save = {"low": calls["low"] * i["error_share"], "high": calls["high"] * i["error_share"]}
            fixes.append({"integration": i["name"], "fix": "Fix the failures so runs are not repeated",
                          "why": f"{i['error_share']:.0%} of its runs failed; each rerun repeats its calls.", "calls_saved": save})
        active = [m for m in months12 if i["monthly"].get(m)]
        rate = r * 12 / max(len(active), 1)  # yearly rate over the months it ran, so short histories still count
        if rate >= cfg["frequent_runs_per_year"]:
            fs = cfg["frequent_saving"]
            save = {"low": calls["low"] * fs["low"], "high": calls["high"] * fs["high"]}
            fixes.append({"integration": i["name"], "fix": "Load changes only, or trigger on events instead of a schedule",
                          "why": f"Runs about {round(rate):,} times a year (at least daily); most runs likely resend unchanged data.", "calls_saved": save})
    # Price each fix as the drop in charged credits, allowance first. Low saving pairs with the low forecast.
    for f in fixes:
        s = f["calls_saved"]
        f["calls_saved"] = {k: round(v) for k, v in s.items()}
        f["credits_saved"] = ({"low": round(_charged(year["low"], allowance) - _charged(year["low"] - s["low"], allowance)),
                               "high": round(_charged(year["high"], allowance) - _charged(year["high"] - s["high"], allowance))}
                              if has_meter else None)
    fixes.sort(key=lambda f: -f["calls_saved"]["high"])
    if allowance is None:
        notes.append("No API allowance known, so every call saved counts as credits saved.")
    elif fixes and has_meter and not any((f["credits_saved"] or {}).get("high") for f in fixes):
        notes.append("Next year's calls stay inside the allowance, so these fixes save effort and headroom, not credits.")
    price = contract.get("price_per_credit")
    for f in fixes:
        if price and f["credits_saved"]:
            f["money_saved"] = {k: round(v * price, 2) for k, v in f["credits_saved"].items()}
    rows.sort(key=lambda r: -r["share"])
    return {"rows": rows, "fixes": fixes, "apis": apis, "year_calls": year, "allowance": allowance,
            "currency": contract.get("currency") or "", "basis": "heuristic", "notes": notes,
            "rate_card": credits.CARD["version"], "illustrative": bool(credits.CARD.get("illustrative"))}
