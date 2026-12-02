"""Module usage, AI usage and API forecast page from a usage capture (USE).

    python -m usage.build <capture.json> --out <dir> [--prices prices.json] [--headcount N] [--contract contract.json]

Writes model.json, usage.html and renewal.html (USE-012). prices.json is the order form (lines of sku and annual_price, mapped to areas by usage/sku_areas.json), so idle
and falling modules can be priced (basis: contract). A real capture's output must go outside the repo (SEC-003); only the synthetic
fixture in usage/fixtures/ may be written inside it.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from usage.model import build_model

ROOT = Path(__file__).resolve().parent.parent


def guard_out(out: Path, cap: dict, from_fixture: bool = False, private_inputs: bool = False) -> None:
    out = out.resolve()
    inside = out == ROOT or ROOT in out.parents
    if inside and private_inputs:
        raise SystemExit(f"refusing to write output built from a contract, prices, headcount or rate card inside the repo ({out}); use the private store")
    if inside and not (cap.get("synthetic") and from_fixture):
        raise SystemExit(f"refusing to write tenant-derived output inside the repo ({out}); use the private store")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prices")
    ap.add_argument("--headcount", type=int)
    ap.add_argument("--contract", help="private JSON from the order form: pool_credits, api_allowance_calls, price_per_credit, currency, agent_meters, headcount")
    ap.add_argument("--ratecard", help="private Flex Credits rate card JSON (Workday's card is not kept in the repo); default $USAGE_RATECARD, else the illustrative example")
    a = ap.parse_args(argv)
    from usage import credits
    credits.load_card(a.ratecard)
    src = Path(a.capture).resolve()
    cap = json.loads(src.read_text())
    if a.headcount:
        cap["headcount"] = a.headcount
    out = Path(a.out)
    guard_out(out, cap, from_fixture=(ROOT / "usage/fixtures") in src.parents,
              private_inputs=bool(a.contract or a.prices or a.headcount or a.ratecard or os.environ.get("USAGE_RATECARD")))
    prices = json.loads(Path(a.prices).read_text()) if a.prices else None
    contract = json.loads(Path(a.contract).read_text()) if a.contract else None
    m = build_model(cap, prices, contract)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps(m, indent=1))
    from usage.page import render
    (out / "usage.html").write_text(render(m))
    from usage.page import render_renewal
    (out / "renewal.html").write_text(render_renewal(m))
    # spike alerts in the tenant timeline ledger's row shape, for the timeline to pick up (private, like everything here)
    (out / "credit_alerts.jsonl").write_text("".join(json.dumps(a) + "\n" for a in (m.get("credit_meter") or {}).get("alerts", [])))
    print(f"wrote {out / 'model.json'}, {out / 'usage.html'} and {out / 'renewal.html'}: {len(m['heat_map']['areas'])} areas, {len(m['proposals'])} proposals")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
