"""Price idle and falling modules from the customer's order form (USE-007).

The prices file is private (it comes from the customer's order form). Two shapes are read:

    {"currency": "USD", "lines": [{"sku": "Workday Expenses", "annual_price": 15000, "areas": [optional override]}]}
    {"Talent Pipeline": 12000, ...}          # older shape: functional area -> yearly price

Order-form lines are mapped to tenant functional areas with usage/sku_areas.json (versioned). A line saves its whole price
only when none of its areas is in use: you cannot drop part of a subscription line. Lines with no mapping are listed.
"""
from __future__ import annotations

import json
from pathlib import Path

MAP = json.loads((Path(__file__).parent / "sku_areas.json").read_text())
IDLE_OK = {"idle", "no_processes"}


def _norm(s: str) -> str:
    return " ".join(str(s).lower().split())


def lookup(sku: str, sku_map: dict = MAP) -> list[str] | None:
    skus = {_norm(k): v for k, v in sku_map["skus"].items()}
    aliases = {_norm(k): _norm(v) for k, v in sku_map.get("aliases", {}).items()}
    n = _norm(sku)
    return skus.get(n) or skus.get(aliases.get(n, ""))


def _lines(prices: dict) -> tuple[list[dict], bool]:
    if isinstance(prices.get("lines"), list):
        return prices["lines"], False
    # older shape: each key is a functional area with its own price
    return [{"sku": k, "annual_price": v, "areas": [k]} for k, v in prices.items() if isinstance(v, (int, float)) and not isinstance(v, bool)], True


def verdict(states: list[str]) -> str:
    if not states:
        return "not_in_tenant"
    if "in_use" in states:
        return "in_use"
    if "falling" in states:
        return "falling"
    if "idle" in states and set(states) <= IDLE_OK:
        return "idle"
    return "unknown"


def price(prices: dict | None, hm: dict, sku_map: dict = MAP) -> dict | None:
    if not prices:
        return None
    by_area = {a["area"]: a for a in hm["areas"]}
    lines, legacy = _lines(prices)
    out, unmapped = [], []
    for ln in lines:
        if not isinstance(ln, dict):
            raise ValueError(f"order-form line must be an object: {ln!r}")
        sku = str(ln.get("sku") or "").strip()
        amt = ln.get("annual_price")
        if not sku or not isinstance(amt, (int, float)) or isinstance(amt, bool) or amt < 0:
            raise ValueError(f"order-form line needs a sku and a non-negative annual_price: {ln!r}")
        areas = ln.get("areas")
        if isinstance(areas, str):
            areas = [areas]
        if areas is not None and not (isinstance(areas, list) and all(isinstance(a, str) for a in areas)):
            raise ValueError(f"order-form line areas must be a list of functional area names: {ln!r}")
        areas = areas or lookup(sku, sku_map)
        if not areas:
            unmapped.append({"sku": sku, "annual_price": amt})
            continue
        found = [{"area": a, "state": by_area[a]["state"]} for a in areas if a in by_area and by_area[a]["enabled"]]
        v = verdict([f["state"] for f in found])
        out.append({"sku": sku, "annual_price": amt, "areas": found,
                    "missing": [a for a in areas if a not in by_area or not by_area[a]["enabled"]],
                    "verdict": v, "in_total": v in ("idle", "falling")})
    illustrative = bool(prices.get("illustrative"))
    return {"currency": str(prices.get("currency") or ""), "illustrative": illustrative, "legacy_shape": legacy,
            "map_version": str(sku_map.get("version") or ""), "map_basis": str(sku_map.get("basis") or ""), "lines": out, "unmapped": unmapped,
            "idle": sum(l["annual_price"] for l in out if l["verdict"] == "idle"),
            "falling": sum(l["annual_price"] for l in out if l["verdict"] == "falling"),
            "basis": "illustrative" if illustrative else "contract"}


def value(of: dict | None, state: str) -> dict:
    """The proposal value for idle_area or falling_area from the priced order form."""
    if not of:
        return {"basis": "not_priced", "reason": "Subscription prices unknown; pass --prices with the order form lines."}
    hit = [l for l in of["lines"] if l["verdict"] == state]
    if not hit:
        return {"basis": "not_priced", "reason": f"No order-form line has only {state} areas; a line with any area in use cannot be dropped."
                + (f" {len(of['unmapped'])} lines are not mapped to areas." if of["unmapped"] else "")}
    amt = sum(l["annual_price"] for l in hit)
    return {"low": amt, "high": amt, "unit": f"{of['currency']} per year".strip(), "basis": of["basis"], "in_total": True,
            "formula": f"order-form price of {len(hit)} lines with no area in use: " + ", ".join(l["sku"] for l in hit)}
