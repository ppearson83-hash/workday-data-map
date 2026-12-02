#!/usr/bin/env python3
"""Versioned benchmark library (ASM-007).

Every threshold a check uses (green_max, amber_max and any numeric param) must resolve to a library entry with a
type and a citation, and the entry records the population it was drawn from. Findings carry the library version,
the entry and a size-fit flag when the assessed organisation falls outside that population.

usage: library.py validate [pack.json ...]   exit 1 on any uncited threshold
       library.py report                     basis types across the packs and the check catalogue
"""
import collections, csv, json, pathlib, re, sys

HERE = pathlib.Path(__file__).resolve().parent
PACKS = HERE.parent / "packs"
TYPES = ("benchmark", "regulation", "framework", "practice", "heuristic")


def load(path=HERE / "library.json"):
    lib = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    lib["by_id"] = {e["id"]: e for e in lib["entries"]}
    return lib


SQL_KEYS = ("metric_sql", "detail_sql", "evidence_sql", "sql")
TRIVIAL = {0, 1}  # 0 and 1 are counting and rounding, not cut-offs


def sql_literals(check):
    """Numbers written into a check's SQL (span > 15, compa-ratio 0.8): they are thresholds too."""
    nums = set()
    for k in SQL_KEYS:
        q = re.sub(r"'[^']*'", "''", str(check.get(k) or ""))  # ignore numbers inside string literals
        q = re.sub(r"\{[a-z_]+\}", "", q)                      # params are checked separately
        for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])", q):
            v = float(m.group(1))
            if v not in TRIVIAL:
                nums.add(int(v) if v.is_integer() else v)
    return sorted(nums)


def thresholds(check, shared=None):
    """Every number a check compares against: its bands, numeric params (shared ones too) and numbers in its SQL."""
    t = {k: check[k] for k in ("green_max", "amber_max") if k in check}
    for k, v in dict(shared or {}, **(check.get("params") or {})).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            t[k] = v
    lits = sql_literals(check)
    if lits:
        t["sql_literals"] = lits
    return t


def catalogue_types(path=HERE / "catalogue_basis.csv"):
    return {r["check_id"]: r["basis_type"] for r in csv.DictReader(open(path, encoding="utf-8"))}


def validate(pack, lib, catalogue=None):
    errs = []
    catalogue = catalogue_types() if catalogue is None else catalogue
    for c in pack["checks"]:
        ref, e = c.get("basis_ref"), lib["by_id"].get(c.get("basis_ref"))
        where = f"{pack.get('pack', '?')}/{c['id']}"
        if not ref:
            errs.append(f"{where}: no basis_ref, so its thresholds are uncited")
            continue
        if not e:
            errs.append(f"{where}: basis_ref {ref} is not in library {lib['version']}")
            continue
        if e.get("type") not in TYPES:
            errs.append(f"{where}: {ref} has type {e.get('type')!r}, not one of {', '.join(TYPES)}")
        if not str(e.get("citation", "")).strip():
            errs.append(f"{where}: {ref} has no citation")
        if c["id"] not in e.get("checks", []):
            errs.append(f"{where}: {ref} does not list this check")
        if c.get("basis", {}).get("type") and c["basis"]["type"] != e.get("type"):
            errs.append(f"{where}: pack says {c['basis']['type']} but {ref} says {e.get('type')}")
        cat = catalogue.get(c.get("catalogue_ref"))
        if cat and cat != e.get("type"):
            errs.append(f"{where}: {ref} is {e.get('type')} but the catalogue ({c['catalogue_ref']}) says {cat}")
        for k, v in thresholds(c, pack.get("shared_params")).items():
            if k not in e.get("thresholds", {}):
                errs.append(f"{where}: threshold {k}={v} is uncited ({ref} has no {k})")
            elif e["thresholds"][k] != v:
                errs.append(f"{where}: threshold {k}={v} differs from {ref} ({e['thresholds'][k]})")
        pop = e.get("population") or {}
        if not {"org_size_min", "org_size_max", "sector", "year"} <= set(pop):
            errs.append(f"{where}: {ref} does not record its population (org_size_min/max, sector, year)")
    return errs


def size_fit(entry, org_size):
    """'fits', 'outside' or 'unknown' for an organisation of org_size workers."""
    pop = entry.get("population") or {}
    lo, hi = pop.get("org_size_min"), pop.get("org_size_max")
    if org_size is None:
        return "unknown"
    if (lo is not None and org_size < lo) or (hi is not None and org_size > hi):
        return "outside"
    return "fits"


def annotate(res, lib, org_size=None):
    """Add the library version to a run and the entry, citation and size fit to each result."""
    res["library_version"] = lib["version"]
    for r in res["results"]:
        e = lib["by_id"].get(r.get("basis_ref"))
        if not e:
            continue
        pop = e["population"]
        rng = (f"{pop['org_size_min'] or 1}" + (f"-{pop['org_size_max']}" if pop.get("org_size_max") else "+")) \
            if (pop.get("org_size_min") or pop.get("org_size_max")) else "any size"
        size = "organisations of any size" if rng == "any size" else f"organisations of {rng} workers"
        sector = "all sectors" if pop.get("sector") in (None, "all") else pop["sector"]
        r["benchmark"] = {"id": e["id"], "type": e["type"], "citation": e["citation"], "library": lib["version"],
                          "population": f"{size}, {sector}, {pop.get('region', 'global')}"
                                        + (f", {pop['year']}" if pop.get("year") else ""),
                          "size_fit": size_fit(e, org_size)}
        r["benchmark"]["size_note"] = {
            "fits": "This organisation's size is inside that population.",
            "unknown": "The organisation's size was not given, so fit with that population was not checked."}.get(
            r["benchmark"]["size_fit"], "")
        if r["benchmark"]["size_fit"] == "outside":
            r["benchmark"]["size_note"] = (f"This organisation ({org_size} workers) is outside the population the "
                                           f"threshold was drawn from ({rng} workers); read the finding as indicative.")
    return res


def basis_line(r):
    """One line for a report: library entry, population and size fit."""
    b = r.get("benchmark")
    if not b:
        return ""
    t = f"Library {b['library']} entry {b['id']}, drawn from {b['population']}."
    return t + (" " + b["size_note"] if b.get("size_note") else "")


NON_PACK = {"ASM-RW-06": "assessment/market/market.py"}  # checks that read the library outside the packs


def orphans(lib, packs=None):
    """Library entries whose checks exist in no pack and are not a declared non-pack user."""
    packs = packs or [json.loads(p.read_text()) for p in sorted(PACKS.glob("*.json"))]
    known = {c["id"] for p in packs for c in p["checks"]} | set(NON_PACK)
    return [f"{e['id']}: check {c} is in no pack" for e in lib["entries"] for c in e.get("checks", []) if c not in known]


def report(lib, packs=None, catalogue=HERE / "catalogue_basis.csv"):
    packs = packs or [json.loads(p.read_text()) for p in sorted(PACKS.glob("*.json"))]
    built = collections.Counter(lib["by_id"][c["basis_ref"]]["type"] for p in packs for c in p["checks"]
                                if c.get("basis_ref") in lib["by_id"])
    cat = collections.Counter(r["basis_type"] for r in csv.DictReader(open(catalogue, encoding="utf-8")))
    return {"library_version": lib["version"], "entries": len(lib["entries"]),
            "built_checks": {t: built.get(t, 0) for t in TYPES}, "built_total": sum(built.values()),
            "catalogue_checks": {t: cat.get(t, 0) for t in TYPES}, "catalogue_total": sum(cat.values())}


if __name__ == "__main__":
    lib = load()
    if len(sys.argv) > 1 and sys.argv[1] == "report":
        rep = report(lib)
        print(f"Benchmark library {rep['library_version']}: {rep['entries']} entries")
        for t in TYPES:
            print(f"  {t:<11} built checks {rep['built_checks'][t]:>3} of {rep['built_total']}   "
                  f"catalogue {rep['catalogue_checks'][t]:>3} of {rep['catalogue_total']}")
        sys.exit(0)
    paths = [pathlib.Path(p) for p in sys.argv[2:]] or sorted(PACKS.glob("*.json"))
    errs = [x for p in paths for x in validate(json.loads(p.read_text()), lib)] + orphans(lib)
    print("\n".join(errs) or f"every threshold in {len(paths)} packs is cited in library {lib['version']}")
    sys.exit(1 if errs else 0)
