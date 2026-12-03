#!/usr/bin/env python3
"""Setup and control checks over a read-only tenant capture (ASM-016).

Loads the capture's CSV files into SQLite, runs a pack of SQL rules whose thresholds live in the pack, and returns
findings that cite their source rows (file and line). Each check also states its coverage: what the capture can and
cannot show. A check whose coverage is partial or not answerable is never reported as green.

usage: engine.py packs/controls.json <capture_dir> > results.json
Stdlib only. Capture files: domain_permissions, bp_policies, bp_definition_steps, security_groups, approval_events
(own_events.py exports this one from this system; a `tenant_`
prefix on file names is ignored).
"""
import csv, json, pathlib, re, sqlite3, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "benchmarks"))
import library  # noqa: E402

TABLES = {"domain_permissions", "bp_policies", "bp_definition_steps", "bp_definitions", "security_groups",
          "approval_events"}
POLICY_ROLES = {"initiating_groups": "initiate", "approve_groups": "approve",
                "approval_or_action_groups": "act", "view_all_groups": "view"}
TRUNCATED = re.compile(r"more groups not shown", re.I)


def load(capture_dir):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.create_function("regexp", 2, lambda p, s: 1 if s is not None and re.search(p, s, re.I) else 0)
    counts, loaded = {}, set()
    for f in sorted(pathlib.Path(capture_dir).glob("*.csv")):
        name = f.stem.removeprefix("tenant_")
        if name not in TABLES or name in loaded:
            continue  # unknown file, or the same table under a second name: first one wins
        with open(f, newline="") as fh:
            reader = csv.DictReader(fh)
            rows, cols = list(reader), list(reader.fieldnames or [])
        if not cols:
            continue
        loaded.add(name)
        quoted = ", ".join('"' + c.replace('"', '""') + '"' for c in cols)
        db.execute(f'CREATE TABLE {name} (_file, _line, {quoted})')
        db.executemany(f'INSERT INTO {name} VALUES ({", ".join("?" * (len(cols) + 2))})',
                       [[f.name, i + 2] + [r[c] for c in cols] for i, r in enumerate(rows)])
        counts[f.name] = len(rows)
    # Long form of the policy group lists: one row per (bp, role, group), keeping the source line
    db.execute("CREATE TABLE bp_group (_file, _line, bp_id, bp_name, role, group_name)")
    if "bp_policies" in loaded:
        for r in db.execute("SELECT * FROM bp_policies").fetchall():
            for col, role in POLICY_ROLES.items():
                for g in (r[col] or "").split(" | ") if col in r.keys() else []:
                    if g.strip():
                        db.execute("INSERT INTO bp_group VALUES (?,?,?,?,?,?)",
                                   (r["_file"], r["_line"], r["bp_id"], r["bp_name"], role, g.strip()))
    return db, counts


def _status(metric, chk):
    if metric is None:
        return "not_answerable"
    s = "green" if metric <= chk["green_max"] else "amber" if metric <= chk["amber_max"] else "red"
    if s == "green" and chk["coverage"]["level"] != "full":
        return "partial"  # nothing found in what we could see is not a pass
    return s


def _sql(chk, key, params):
    """Fill {name} placeholders from params; lists become SQL regex alternations."""
    q = chk[key]
    for k, v in params.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            q = q.replace("{" + k + "}", repr(v))  # numbers stay numbers, so comparisons are numeric
        else:
            q = q.replace("{" + k + "}", "'" + ("|".join(v) if isinstance(v, list) else str(v)).replace("'", "''") + "'")
    return q


def run_check(db, chk, shared=None):
    params = dict(shared or {}, **chk.get("params", {}))
    res = {"threshold": params.get("max_initiators")} if "max_initiators" in params else {}
    res.update({k: chk.get(k) for k in ("id", "catalogue_ref", "title", "question", "why_it_matters", "fix_hint",
                                   "basis", "basis_ref", "coverage", "green_max", "amber_max", "unit", "population_unit")})
    if chk["coverage"]["level"] == "not_answerable":
        res.update(metric=None, status="not_answerable", evidence=[], detail=[])
        return res
    sql = " ".join(chk.get(k, "") for k in ("metric_sql", "evidence_sql", "detail_sql"))
    have = loaded_tables(db) - ({"bp_group"} if "bp_policies" not in loaded_tables(db) else set())
    missing = sorted(t for t in TABLES | {"bp_group"} if re.search(rf"\b{t}\b", sql) and t not in have)
    if missing:  # a check over a file the capture lacks is unanswerable, never an empty pass
        res.update(metric=None, status="not_answerable", evidence=[], detail=[], examples=[],
                   note="The capture has no " + ", ".join("bp_policies" if t == "bp_group" else t for t in missing)
                   + " file, so this check cannot run.")
        return res
    row = db.execute(_sql(chk, "metric_sql", params)).fetchone()
    res["metric"], res["population"] = row["metric"], row["population"]
    res["status"] = "policy_needed" if chk.get("finding") is False else _status(row["metric"], chk)
    if isinstance(chk.get("unit"), list):
        res["unit"] = chk["unit"][0] if row["metric"] == 1 else chk["unit"][1]
    res["evidence"] = [dict(r) for r in db.execute(_sql(chk, "evidence_sql", params))] if chk.get("evidence_sql") else []
    res["detail"] = [dict(r) for r in db.execute(_sql(chk, "detail_sql", params))] if chk.get("detail_sql") else []
    seen, res["examples"] = set(), []
    for r in res["evidence"]:  # first three distinct plain-language examples, e.g. "<group> can record in <domain>"
        text = chk["example"].format(**r) if chk.get("example") else ""
        key = next(iter(r.values()), None) if chk["id"] != "CTL-BP-04b" else text
        if text and key not in seen and len(res["examples"]) < 3:
            seen.add(key)
            res["examples"].append(text)
    return res


def run_pack(pack, capture_dir, org_size=None):
    db, counts = load(capture_dir)
    limits = [dict(r) for r in db.execute(
        "SELECT COUNT(*) AS truncated_rows, COUNT(DISTINCT domain_id) AS domains_with_truncated_groups "
        "FROM domain_permissions WHERE group_name REGEXP 'more groups not shown'")] if "domain_permissions" in loaded_tables(db) else []
    res = {"pack": pack["pack"], "rows_read": counts, "capture_limits": limits,
           "results": [run_check(db, c, pack.get("shared_params")) for c in pack["checks"]]}
    return library.annotate(res, library.load(), org_size=org_size)  # ASM-007; a capture has no headcount


def loaded_tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


if __name__ == "__main__":
    # usage: engine.py packs/controls.json capture_dir [org_size]   (org_size: workers, for the benchmark size fit)
    json.dump(run_pack(json.load(open(sys.argv[1])), sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None),
              sys.stdout, indent=1)
