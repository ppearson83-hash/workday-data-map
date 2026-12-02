"""Renewal pack (USE-012): what the customer does not use, and how big a Flex Credit pool to buy.

Combines the order-form pricing of idle and falling modules (USE-007) with the 12-month credit forecast (USE-009).
The pool recommendation always states the case it sizes for and the 80% range around it (levers.json "renewal").
"""
from __future__ import annotations

import math

from usage.model import LEVERS


def pool_advice(credits: dict | None, contract: dict | None) -> dict:
    cfg = LEVERS["renewal"]
    contract = contract or {}
    if not credits:
        return {"recommended": None, "reason": "No credit forecast in this build."}
    y = credits["year"]
    case, block = cfg["case"], cfg["block_credits"]
    need = y[case]
    rec = math.ceil(need / block) * block if need > 0 else 0
    out = {"recommended": rec, "case": case, "case_label": cfg["case_labels"][case], "block": block,
           "range": [round(y["low"]), round(y["high"])], "point": round(y["point"]),
           "illustrative": bool((credits.get("rate_card") or {}).get("illustrative")), "current": credits.get("pool"),
           "basis": "forecast", "note": cfg["note"]}
    gaps = []
    if credits.get("unmapped_agents"):
        gaps.append(f"{len(credits['unmapped_agents'])} agents have no meter on the rate card and are not counted")
    if (credits.get("api_allowance") or {}).get("basis") not in (None, "contract"):
        gaps.append("the API allowance is an estimate, not the contract figure")
    out["gaps"] = gaps
    if rec == 0:
        out["reason"] = ("No metered use is forecast for the next 12 months. Check that the API Activity Report and agent sessions are in the capture."
                         + (" " + "; ".join(g[0].upper() + g[1:] for g in gaps) + "." if gaps else ""))
    cur = credits.get("pool")
    if cur:
        # judged against the credits needed in the chosen case, not the rounded-up recommendation
        out["gap"] = round(cur - need)
        out["current_verdict"] = ("smaller than needed" if cur < need else "larger than needed" if (cur - rec >= block or (rec == 0 and cur > 0)) else "about right")
    price = contract.get("price_per_credit")
    if price and rec:
        out["money"] = {"currency": str(contract.get("currency") or ""), "recommended": round(rec * price, 2),
                        "range": [round(y["low"] * price, 2), round(y["high"] * price, 2)],
                        "gap": round(out["gap"] * price, 2) if "gap" in out else None}
    return out


def modules(m: dict) -> dict:
    of = m.get("order_form")
    hm = m["heat_map"]
    if of:
        pick = lambda st: [{"name": l["sku"], "price": l["annual_price"], "areas": [a["area"] for a in l["areas"]]} for l in of["lines"] if l["verdict"] == st]
        return {"priced": True, "currency": of["currency"], "basis": of["basis"], "illustrative": of["illustrative"],
                "idle": pick("idle"), "falling": pick("falling"), "idle_total": of["idle"], "falling_total": of["falling"],
                "unmapped": [u["sku"] for u in of["unmapped"]]}
    pick = lambda st: [{"name": a["area"], "price": None, "areas": [a["area"]]} for a in hm["areas"] if a["state"] == st and a["enabled"]]
    return {"priced": False, "currency": "", "basis": "not_priced", "illustrative": False, "idle": pick("idle"), "falling": pick("falling"),
            "idle_total": None, "falling_total": None, "unmapped": [],
            "reason": "No order form given (--prices), so modules are listed by functional area and not priced."}


def pack(m: dict, contract: dict | None = None) -> dict:
    mods = modules(m)
    pool = pool_advice(m.get("credits"), contract)
    head = []
    cur = f" {mods['currency']}" if mods["currency"] else ""
    noun = lambda n: ("order-form line" if mods["priced"] else "functional area") + ("" if n == 1 else "s")
    if mods["idle"]:
        n = len(mods["idle"])
        head.append(f"{n} {noun(n)} {'has' if n == 1 else 'have'} no activity in 12 months"
                    + (f", worth {mods['idle_total']:,.0f}{cur} a year" if mods["priced"] else ""))
    if mods["falling"]:
        n = len(mods["falling"])
        head.append(f"{n} {noun(n)} {'is' if n == 1 else 'are'} falling" + (f" ({mods['falling_total']:,.0f}{cur} a year)" if mods["priced"] else ""))
    if pool.get("recommended") == 0:
        head.append("no metered Flex Credit use is forecast" + (", but " + " and ".join(pool["gaps"]) if pool.get("gaps") else ", so no pool is needed on this forecast"))
    elif pool.get("recommended") is not None:
        head.append(f"recommended Flex Credit pool {pool['recommended']:,} credits ({pool['case_label']}; 80% range {pool['range'][0]:,} to {pool['range'][1]:,})"
                    + (" (" + "; ".join(pool["gaps"]) + ")" if pool.get("gaps") else ""))
    h = "; ".join(head)
    return {"headline": h[0].upper() + h[1:] + "." if head else "Nothing to change at renewal on this capture.", "modules": mods, "pool": pool,
            "agents_not_worth_it": [a["agent"] for a in (m.get("agent_worth") or {}).get("rows", []) if a.get("verdict") == "not worth it"]}
