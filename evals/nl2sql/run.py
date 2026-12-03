"""Golden-question eval for the explorer's plain-English SQL box (AI-032).

  python3 evals/nl2sql/run.py                      reference mode (CI, no model): every reference_sql runs on data/,
                                                   returns rows, and passes the browser's checks (nl2sql/guard.mjs via node, then DuckDB's parser)
  python3 evals/nl2sql/run.py --endpoint https://workday-data-map.wdmap.workers.dev/api/nl2sql
                                                   model mode: asks each question, vets the SQL the same way the browser
                                                   does, runs it on data/ and scores it against the reference
  --only NL-001,NL-004                             a subset

Scoring (model mode): answer "scalar" passes when the first row of the result holds the reference number; "set" passes
when some column of the result holds every value of the reference's first column (order and extra rows ignored);
"none" passes when the SQL returns the no-data sentence or zero rows. Exit 1 below the suite's min_score.
A scorecard goes to evals/scorecards/out/nl2sql-<mode>.json and .md.
"""
import argparse
import json
import pathlib
import subprocess
import sys
import time
import urllib.request

import duckdb

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
from nl2sql_schema import VIEWS  # noqa: E402



def load_cases(path=ROOT / "evals" / "nl2sql" / "cases.jsonl"):
    lines = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    return lines[0], lines[1:]


def connect():
    con = duckdb.connect()
    for name, (f, _) in VIEWS.items():
        con.execute(f"create view {name} as select * from read_parquet('{ROOT / 'data' / (f + '.parquet')}')")
    return con


def vet(con, sqls):
    """The browser's checks (app.js vetSql): guardSql, then DuckDB's parser must name only the map's views
    (get_table_names, the C++ GetTableNames DuckDB-WASM's getTableNames uses) and bind one statement (EXPLAIN here,
    prepare() there; neither runs the query). Returns [{ok, reason}]."""
    script = (
        "import { guardSql, checkTables } from './nl2sql/guard.mjs';"
        "let d='';process.stdin.on('data',c=>d+=c).on('end',()=>{const {sqls}=JSON.parse(d);"
        "console.log(JSON.stringify(sqls.map(s=>guardSql(s))));});"
    )
    out = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, check=True, capture_output=True,
                         text=True, input=json.dumps({"sqls": sqls}))
    guarded = json.loads(out.stdout)
    views = {v.lower() for v in VIEWS}
    res = []
    for g in guarded:
        if not g["ok"]:
            res.append(g); continue
        try:
            bad = [t for t in con.get_table_names(g["sql"]) if t.lower() not in views]
            if bad:
                res.append({"ok": False, "reason": f"reads {bad[0]}, which is not one of the map's views"}); continue
            con.execute("explain " + g["sql"])
            res.append({"ok": True})
        except Exception as e:  # noqa: BLE001
            res.append({"ok": False, "reason": f"DuckDB refused it: {e}"})
    return res


def score(kind, ref_rows, got_rows):
    if kind == "none":
        return not got_rows or any("no data" in str(v).lower() for v in got_rows[0])
    if not got_rows:
        return False
    if kind == "scalar":
        return ref_rows[0][0] in got_rows[0]
    want = {r[0] for r in ref_rows}
    cols = list(zip(*got_rows))
    return any(want <= set(c) for c in cols)


def ask(endpoint, question):
    req = urllib.request.Request(endpoint, data=json.dumps({"question": question}).encode(),
                                 headers={"Content-Type": "application/json",
                                          # AI-043: Cloudflare answers 403 to the default Python-urllib agent
                                          "User-Agent": "workday-data-map-evals/1.0 (+nl2sql)"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint")
    ap.add_argument("--only")
    ap.add_argument("--sample", type=int, default=0, help="AI-039: a dated subset of this many cases (free-model budget)")
    ap.add_argument("--seed", default="")
    ap.add_argument("--report-only", action="store_true", help="report the score; exit 0 below the minimum")
    a = ap.parse_args(argv)
    head, cases = load_cases()
    if a.only:
        keep = set(a.only.split(","))
        cases = [c for c in cases if c["id"] in keep]
    if a.sample and a.sample < len(cases):
        import hashlib
        cases = sorted(cases, key=lambda c: hashlib.sha256((a.seed + c["id"]).encode()).hexdigest())[:a.sample]
    con = connect()
    results = []
    if not a.endpoint:
        verdicts = vet(con, [c["reference_sql"] for c in cases])
        for c, v in zip(cases, verdicts):
            rows = con.execute(c["reference_sql"]).fetchall()
            ok = v["ok"] and bool(rows)
            results.append({"id": c["id"], "pass": ok, "rows": len(rows), "why": "" if ok else v.get("reason") or "no rows"})
        mode = "reference"
    else:
        for c in cases:
            t0 = time.time()
            try:
                r = ask(a.endpoint, c["question"])
            except Exception as e:  # noqa: BLE001
                results.append({"id": c["id"], "pass": False, "why": f"request failed: {e}"}); continue
            sql = r.get("sql") or ""
            v = vet(con, [sql])[0] if r.get("ok") else {"ok": False, "reason": r.get("reason") or r.get("error")}
            ok, why = False, v.get("reason", "")
            if v["ok"]:
                try:
                    ok = score(c["answer"], con.execute(c["reference_sql"]).fetchall(), con.execute(sql).fetchmany(5000))
                    why = "" if ok else "result does not hold the reference answer"
                except Exception as e:  # noqa: BLE001
                    why = f"SQL error: {e}"
            results.append({"id": c["id"], "pass": ok, "why": why, "sql": sql, "model": r.get("model"),
                            "secs": round(time.time() - t0, 1)})
            time.sleep(11)  # stay under the Worker's 6 a minute per address
        mode = "model"
    passed = sum(r["pass"] for r in results)
    sc = passed / max(1, len(results))
    out = ROOT / "evals" / "scorecards" / "out"
    out.mkdir(parents=True, exist_ok=True)
    card = {"suite": head["suite"], "version": head["version"], "mode": mode, "endpoint": a.endpoint, "score": round(sc, 3),
            "passed": passed, "total": len(results), "results": results}
    (out / f"nl2sql-{mode}.json").write_text(json.dumps(card, indent=1))
    md = [f"# NL2SQL eval ({mode})", "", f"Score {passed}/{len(results)} ({sc:.0%}), min {head['min_score']:.0%}", "",
          "| Case | Pass | Why |", "|---|---|---|"] + [f"| {r['id']} | {'yes' if r['pass'] else 'no'} | {r['why']} |" for r in results]
    (out / f"nl2sql-{mode}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    floor = 1.0 if mode == "reference" else head["min_score"]
    if sc < floor and a.report_only:
        print(f"Score below the minimum {floor:.0%}; reported only (--report-only).")
        return 0
    return 0 if sc >= floor else 1


if __name__ == "__main__":
    sys.exit(main())
