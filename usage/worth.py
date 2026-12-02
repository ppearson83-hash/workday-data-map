"""Is this agent worth it (USE-010): yearly Flex Credits for each agent against the time it could save.

    worth.assess(model, contract) -> one row per agent with a meter and processes to work on:
        processes and their people-started events (last 12 months), units the agent might take (take-up low-high),
        credits a year at the agent's meter, hours and time value saved, and, when a price per credit is given,
        a verdict per event (take-up cancels out): "worth it" when the lowest time value of one event beats the credit cost of
        one meter unit, "not worth it" when the highest is below it, else "depends". Time value is in levers.json's
        currency; a contract priced in another currency gets "currencies differ" rather than a mixed comparison.

Every figure is a heuristic (levers.json agent_worth and time_value): one process event = one meter unit, and the agent
takes 20-60% of the people-started events. Replace both with a pilot's numbers. Rates come from the loaded rate card
(credits.load_card); Workday's card is private.
"""
from __future__ import annotations

from usage import credits
from usage.model import LEVERS


def processes_for(agent: str) -> list[str]:
    hits = []
    for word, procs in LEVERS["agent_worth"]["agent_processes"].items():
        if word.lower() in (agent or "").lower():
            hits += [p for p in procs if p not in hits]
    return hits


def assess(model: dict, contract: dict | None = None) -> dict:
    contract = contract or {}
    aw, tv = LEVERS["agent_worth"], LEVERS["time_value"]
    take, mins, cph = aw["take_up"], tv["minutes_per_event"], tv["cost_per_hour"]
    price = contract.get("price_per_credit")
    same_currency = not contract.get("currency") or contract["currency"] == tv["currency"]
    vol = model.get("process_volume") or {}
    rows, skipped = [], []
    for a in model["ai"]["agents"]:
        name = a["agent"]
        mid = credits.meter_for(name, contract.get("agent_meters") or {})
        procs = [p for p in processes_for(name) if vol.get(p)]
        if not mid or not procs:
            skipped.append({"agent": name, "status": a["status"],
                            "reason": "no meter on the rate card" if not mid else "no matching processes with volume"})
            continue
        manual = sum(vol[p]["events"] - vol[p]["auto"] for p in procs)
        units = {"low": manual * take["low"], "high": manual * take["high"]}
        cr = {k: round(credits.credits_for(mid, u)) for k, u in units.items()}
        hours = {"low": units["low"] * mins["low"] / 60, "high": units["high"] * mins["high"] / 60}
        value = {"low": round(hours["low"] * cph["low"], -1), "high": round(hours["high"] * cph["high"], -1)}
        row = {"agent": name, "status": a["status"], "meter": mid, "meter_label": credits.METERS[mid]["meter"],
               "processes": [{"process": p, "people_started": vol[p]["events"] - vol[p]["auto"]} for p in procs],
               "people_started": manual, "units": {k: round(v) for k, v in units.items()}, "credits": cr,
               "hours": {k: round(v) for k, v in hours.items()}, "time_value": value,
               "credits_per_hour_saved": {"best": round(credits.credits_for(mid, 1) * 60 / mins["high"], 2) if mins["high"] else None,
                                          "worst": round(credits.credits_for(mid, 1) * 60 / mins["low"], 2) if mins["low"] else None}}
        if price and same_currency:
            row["credit_cost"] = {k: round(credits.credits_for(mid, u) * price, 2) for k, u in units.items()}
            # Per event, so take-up cancels out: cost of one meter unit against the time value of one event.
            unit_cost = credits.credits_for(mid, 1) * price
            v_lo, v_hi = mins["low"] / 60 * cph["low"], mins["high"] / 60 * cph["high"]
            row["per_event"] = {"credit_cost": round(unit_cost, 4), "value_low": round(v_lo, 4), "value_high": round(v_hi, 4)}
            row["verdict"] = "worth it" if v_lo > unit_cost else "not worth it" if v_hi < unit_cost else "depends"
        else:
            row["verdict"] = "needs price" if not price else "currencies differ"
        rows.append(row)
    rows.sort(key=lambda r: -r["time_value"]["high"])
    return {"rows": rows, "skipped": skipped, "currency": tv["currency"], "credit_currency": contract.get("currency") or tv["currency"], "price_per_credit": price,
            "basis": "heuristic", "rate_card": credits.CARD["version"], "illustrative": bool(credits.CARD.get("illustrative")),
            "assumptions": f"One process event = one meter unit; the agent takes {take['low']:.0%}-{take['high']:.0%} of people-started events; "
                           f"{mins['low']}-{mins['high']} minutes saved per event at {cph['low']}-{cph['high']} {tv['currency']} per hour."}
