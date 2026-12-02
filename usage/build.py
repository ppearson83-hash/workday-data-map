"""Module usage, AI usage and API forecast page from a usage capture (USE).

    python -m usage.build <capture.json> --out <dir> [--prices prices.json] [--headcount N]

Writes model.json and usage.html. prices.json maps a functional area name to its yearly order-form price, so idle
areas can be priced (basis: contract). A real capture's output must go outside the repo (SEC-003); only the synthetic
fixture in usage/fixtures/ may be written inside it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from usage.model import build_model

ROOT = Path(__file__).resolve().parent.parent


def guard_out(out: Path, cap: dict, from_fixture: bool = False) -> None:
    out = out.resolve()
    inside = out == ROOT or ROOT in out.parents
    if inside and not (cap.get("synthetic") and from_fixture):
        raise SystemExit(f"refusing to write tenant-derived output inside the repo ({out}); use the private store")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prices")
    ap.add_argument("--headcount", type=int)
    a = ap.parse_args(argv)
    src = Path(a.capture).resolve()
    cap = json.loads(src.read_text())
    if a.headcount:
        cap["headcount"] = a.headcount
    out = Path(a.out)
    guard_out(out, cap, from_fixture=(ROOT / "usage/fixtures") in src.parents)
    prices = json.loads(Path(a.prices).read_text()) if a.prices else None
    m = build_model(cap, prices)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.json").write_text(json.dumps(m, indent=1))
    from usage.page import render
    (out / "usage.html").write_text(render(m))
    print(f"wrote {out / 'model.json'} and {out / 'usage.html'}: {len(m['heat_map']['areas'])} areas, {len(m['proposals'])} proposals")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
