"""Build the canonical BP registry and the BP alias table from the HR and PSA KBs.

    python3 -m kb.build_bp_aliases               # from the masters (kb.snapshot.MASTERS), as committed
    python3 -m kb.build_bp_aliases --snapshot    # from kb/snapshot/ (no tenant BP type names)
    python3 -m kb.build_bp_aliases <hr dir> <psa dir> [<finance dir>]

Run it after python3 -m kb.refresh. The default reads the masters because the
Finance tenant BP type names (finance-kb/tenant/tenant_bp_policies.csv) are
aliases too, and tenant/ is not copied into the snapshot (SEC-003).

Writes kb/bp_registry.csv (one row per canonical bp_id) and kb/bp_aliases.csv
(one row per (source_kb, alias); every alias maps to exactly one bp_id).
Deterministic: same inputs give byte-identical outputs."""
import csv
import sys
from pathlib import Path

from kb import snapshot
from kb.keys import REPO, bp_id_from_name, check_format

# Name variants in hr-kb web_services_hr.bp_type that are the same Workday BP.
HR_NAME_MERGES = {
    "Legal Name Change": "change_legal_name",
    "Personal Information Change": "change_personal_information",
    "Preferred Name Change": "change_preferred_name",
    "Home Contact Change": "change_home_contact_information",
}
HR_SKIP = {"", "any (cancel)", "any (rescind)"}
# Where a PSA alias collides with a real Workday BP type of the same name, the
# Workday BP type wins and the PSA alias is redirected (reason in note).
PSA_OVERRIDES = {
    "assign_roles": ("assign_roles", "Assign Roles is its own Workday BP type (HR uses it); PSA mapped it to edit_project"),
}


def read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def title(bp_id):
    return bp_id.replace("_", " ").title()


def build(hr_kb: Path, psa_kb: Path, finance_kb: Path = None):
    registry = {}   # bp_id -> {name, kbs:set, source}
    aliases = {}    # (kb, alias) -> row

    def reg(bp_id, name, kb, source):
        assert check_format("bp_id", bp_id) is None, bp_id
        r = registry.setdefault(bp_id, {"bp_name": name, "kbs": set(), "source": source})
        r["kbs"].add(kb)

    def alias(kb, value, kind, src, canonical, note=""):
        key = (kb, value)
        if key in aliases:
            assert aliases[key]["canonical_bp_id"] == canonical, (key, canonical, aliases[key])
            return
        aliases[key] = {"source_kb": kb, "alias": value, "alias_kind": kind, "source_file": src,
                        "canonical_bp_id": canonical, "note": note}

    # PSA canonical list first: its ids are already snake_case.
    for r in read(psa_kb / "business_processes/business_processes.csv"):
        reg(r["bp_id"], r["bp_name"], "psa", "psa-kb/business_processes/business_processes.csv")
    # HR BP names.
    # (kb.conform renamed hr-kb's bp_type, a display name, to bp_name next to bp_id.)
    hr_name = lambda r: r["bp_name"] if "bp_name" in r else r["bp_type"]
    for r in read(hr_kb / "data/business_processes_hr.csv"):
        bid = bp_id_from_name(hr_name(r))
        reg(bid, hr_name(r), "hr", "hr-kb/data/business_processes_hr.csv")
        alias("hr", hr_name(r), "name", "data/business_processes_hr.csv", bid)
    for r in read(hr_kb / "data/web_services_hr.csv"):
        name = hr_name(r)
        if name in HR_SKIP:
            continue
        bid = HR_NAME_MERGES.get(name) or bp_id_from_name(name)
        if bid not in registry:
            reg(bid, name, "hr", "hr-kb/data/web_services_hr.csv")
        else:
            registry[bid]["kbs"].add("hr")
        alias("hr", name, "name", "data/web_services_hr.csv", bid,
              "name variant" if name in HR_NAME_MERGES else "")
    # PSA aliases.
    for r in read(psa_kb / "bp_aliases.csv"):
        a = r["alias_bp_id"]
        canonical, note = r["canonical_bp_id"] or a, r["note"]
        if a in PSA_OVERRIDES:
            canonical, note = PSA_OVERRIDES[a]
        if canonical not in registry:
            reg(canonical, title(canonical), "psa", "psa-kb/bp_aliases.csv")
        else:
            registry[canonical]["kbs"].add("psa")
        alias("psa", a, "id", "bp_aliases.csv", canonical, note)

    # Finance: canonical ids from business_processes.csv; tenant BP type names as name aliases.
    if finance_kb:
        for r in read(finance_kb / "business_processes/business_processes.csv"):
            bid = r["bp_id"]
            if bid not in registry:
                reg(bid, r["bp_name"], "finance", "finance-kb/business_processes/business_processes.csv")
            else:
                registry[bid]["kbs"].add("finance")
            if r["bp_name"] and r["bp_name"] != bid:
                alias("finance", r["bp_name"], "name", "business_processes/business_processes.csv", bid)
        tenant = finance_kb / "tenant/tenant_bp_policies.csv"
        for r in (read(tenant) if tenant.is_file() else []):
            for name in r["bp_name"].split(" | "):
                if name:
                    alias("finance", name, "name", "tenant/tenant_bp_policies.csv", r["bp_id"], "tenant BP type name")

    # Contract rule: an id that is canonical is never an alias for something else.
    for (kb, a), row in aliases.items():
        if a in registry and row["canonical_bp_id"] != a:
            raise SystemExit(f"alias {kb}:{a} is itself a canonical bp_id but maps to {row['canonical_bp_id']}")
    return registry, aliases


def write(registry, aliases, out_dir=REPO / "kb"):
    with open(out_dir / "bp_registry.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["bp_id", "bp_name", "kbs", "source"])
        for bid in sorted(registry):
            r = registry[bid]
            w.writerow([bid, r["bp_name"], " | ".join(sorted(r["kbs"])), r["source"]])
    with open(out_dir / "bp_aliases.csv", "w", newline="") as f:
        cols = ["source_kb", "alias", "alias_kind", "canonical_bp_id", "source_file", "note"]
        w = csv.DictWriter(f, cols, lineterminator="\n")
        w.writeheader()
        for k in sorted(aliases):
            w.writerow(aliases[k])


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--snapshot"]:
        hr, psa, fin = (snapshot.kb_dir(k) for k in ("hr", "psa", "finance"))
    elif not args:
        hr, psa, fin = (snapshot.MASTERS[k] for k in ("hr", "psa", "finance"))
    else:
        hr, psa = (Path(p) for p in args[:2])
        fin = Path(args[2]) if len(args) > 2 else None
    registry, aliases = build(hr, psa, fin)
    write(registry, aliases)
    print(f"{len(registry)} canonical bp_ids, {len(aliases)} aliases")
