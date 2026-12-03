#!/usr/bin/env python3
"""HR-019: write blueprint/core/policy/people_rules.sql from assessment/dryrun/rules.json.

    python3 assessment/dryrun/build_rules_sql.py            # rewrite the file
    python3 assessment/dryrun/build_rules_sql.py --check    # exit 1 if the committed file is out of date

Each param of a rule is resolved from where rules.json says it comes from: 'assessment' reads the named threshold of
the assessment check (the pack's own values, which assessment/benchmarks/library.py validate() holds equal to the
benchmark library), 'catalogue' takes the value written in rules.json after checking the catalogue's threshold text
(kb/library/assessment/checks.csv) says it. blueprint/core/migrate.sh applies the generated file after the
migrations, so the database's hr_people_rule follows the repository, not a migration.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "assessment" / "dryrun" / "rules.json"
PACKS = ROOT / "assessment" / "packs"
CATALOGUE = ROOT / "kb" / "library" / "assessment" / "checks.csv"
OUT = ROOT / "blueprint" / "core" / "policy" / "people_rules.sql"
SEVERITIES = ("info", "warning", "error")
EVENT_TYPES = ("hire", "change_job")
sys.path.insert(0, str(ROOT / "assessment" / "benchmarks"))
import library  # noqa: E402


def assessment_checks(packs_dir: Path = PACKS) -> dict:
    out = {}
    for f in sorted(packs_dir.glob("*.json")):
        pack = json.loads(f.read_text(encoding="utf-8"))
        for c in pack.get("checks", []):
            out[c["id"]] = (c, pack.get("shared_params"))
    return out


def catalogue(path: Path = CATALOGUE) -> dict:
    return {r["check_id"]: r for r in csv.DictReader(open(path, encoding="utf-8"))}


def resolve(doc: dict, checks: dict | None = None, cat: dict | None = None) -> list[dict]:
    """The rules with every param a number. Raises ValueError on a rule that does not match its sources."""
    checks = assessment_checks() if checks is None else checks
    cat = catalogue() if cat is None else cat
    out, seen = [], set()
    for r in doc["rules"]:
        rid = r["rule_id"]
        if rid in seen:
            raise ValueError(f"{rid}: listed twice")
        seen.add(rid)
        if r["check_ref"] not in cat:
            raise ValueError(f"{rid}: check {r['check_ref']} is not in the check catalogue")
        if r["severity"] not in SEVERITIES:
            raise ValueError(f"{rid}: severity {r['severity']!r} is not one of {SEVERITIES}")
        if not r["applies_to"] or set(r["applies_to"]) - set(EVENT_TYPES):
            raise ValueError(f"{rid}: applies_to must be some of {EVENT_TYPES}")
        for k in ("title", "why_it_matters", "next_step"):
            if not str(r.get(k) or "").strip():
                raise ValueError(f"{rid}: no {k}")
        asm = r.get("assessment_check")
        if asm:
            if asm not in checks:
                raise ValueError(f"{rid}: assessment check {asm} is not in any pack")
            if checks[asm][0].get("catalogue_ref") != r["check_ref"]:
                raise ValueError(f"{rid}: {asm} is catalogue check {checks[asm][0].get('catalogue_ref')}, not {r['check_ref']}")
        params = {}
        for name, src in r["params"].items():
            if src["from"] == "assessment":
                if not asm:
                    raise ValueError(f"{rid}: param {name} comes from the assessment but the rule names no assessment check")
                t = library.thresholds(*checks[asm])
                if src["key"] not in t:
                    raise ValueError(f"{rid}: {asm} has no threshold {src['key']}")
                v = t[src["key"]]
                if "index" in src:
                    v = v[src["index"]]
            elif src["from"] == "catalogue":
                if src["text"] not in cat[r["check_ref"]]["threshold"]:
                    raise ValueError(f"{rid}: the catalogue's threshold for {r['check_ref']} does not say {src['text']!r}")
                v = src["value"]
                m = re.search(r"\d+(?:\.\d+)?", src["text"])
                said = float(m.group()) / (100 if src["text"].rstrip().endswith("%") else 1) if m else None
                if said is None or abs(said - v) > 1e-9:
                    raise ValueError(f"{rid}: param {name} is {v} but its catalogue text {src['text']!r} says {said}")
            else:
                raise ValueError(f"{rid}: param {name} comes from {src['from']!r}, not assessment or catalogue")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError(f"{rid}: param {name} is not a number")
            params[name] = v
        out.append({"rule_id": rid, "check_ref": r["check_ref"], "assessment_check": asm,
                    "applies_to": r["applies_to"], "severity": r["severity"], "params": params,
                    "title": r["title"], "why_it_matters": r["why_it_matters"], "next_step": r["next_step"]})
    return out


def render(rules: list[dict]) -> str:
    body = json.dumps(rules, indent=1, ensure_ascii=False)
    if "$rules$" in body or "$people$" in body:
        raise ValueError("a rule's text contains an SQL quote tag ($rules$ or $people$)")
    return ("-- Generated by assessment/dryrun/build_rules_sql.py from assessment/dryrun/rules.json and the assessment's\n"
            "-- thresholds; do not edit (HR-019).\n"
            "-- Applied by blueprint/core/migrate.sh after the migrations: replaces every row of hr_people_rule.\n"
            "do $people$ begin\n"
            "  if to_regprocedure('hr_load_people_rules(jsonb)') is not null then\n"
            f"    perform hr_load_people_rules($rules${body}$rules$::jsonb);\n"
            "  end if;\n"
            "end $people$;\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    text = render(resolve(json.loads(RULES.read_text(encoding="utf-8"))))
    if a.check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print(f"{OUT.relative_to(ROOT)} is out of date: run python3 assessment/dryrun/build_rules_sql.py", file=sys.stderr)
            return 1
        print("people rules: up to date")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
