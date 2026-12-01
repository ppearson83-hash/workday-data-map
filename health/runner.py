#!/usr/bin/env python3
"""Run a health pack against a `call(tool, args) -> {"total": int, "rows": [dict, ...]}` function.
Stdlib only. The JS twin (runner.mjs) must agree on every fixture. Format: health/README.md."""
import datetime, hashlib, json, re, sys

MAX_ROWS = 2000


class Unavailable(Exception):
    """Raised by `call` when a tool is not available (gives status 'skipped')."""


def _date(v):
    return datetime.date.fromisoformat(str(v)[:10])


def matches(row, rule, as_of):
    if "all" in rule:
        return all(matches(row, r, as_of) for r in rule["all"])
    if "any" in rule:
        return any(matches(row, r, as_of) for r in rule["any"])
    v, op, want = row.get(rule["field"]), rule["op"], rule.get("value")
    empty = v is None or v == "" or v == []
    if op == "empty":
        return empty
    if op == "not_empty":
        return not empty
    if op == "eq":
        return v == want
    if op == "ne":
        return v != want
    if op == "in":
        return v in want
    if op == "not_in":
        return v not in want
    if empty:
        return False
    if op == "gt":
        return float(v) > float(want)
    if op == "lt":
        return float(v) < float(want)
    if op == "older_than_days":
        return (_date(as_of) - _date(v)).days > int(want)
    raise ValueError(f"unknown op {op}")


_TOKEN = re.compile(r"\{\{as_of(?:-(\d+)d)?\}\}")


def render(args, as_of):
    """Fill {{as_of}} and {{as_of-30d}} tokens in string args with ISO dates relative to the run date."""
    d0 = _date(as_of)
    sub = lambda m: (d0 - datetime.timedelta(days=int(m.group(1) or 0))).isoformat()
    return {k: _TOKEN.sub(sub, v) if isinstance(v, str) else v for k, v in args.items()}


def _rows(call, q, max_rows):
    args = dict(q["args"], limit=200)
    out, total = [], None
    while True:
        page = call(q["tool"], args)
        total = page["total"] if total is None else total
        out += page["rows"]
        if not page.get("next_cursor") or len(out) >= max_rows:
            return total, out[:max_rows]
        args = dict(q["args"], limit=200, cursor=page["next_cursor"])


def run_check(chk, call, as_of):
    chk = {k: (dict(v, args=render(v["args"], as_of)) if k in ("population", "failing") else v) for k, v in chk.items()}
    res = {"id": chk["id"], "status": "error", "metric": None, "population": None, "failing": None, "evidence": []}
    try:
        if "failing" in chk:
            page = call(chk["failing"]["tool"], dict(chk["failing"]["args"], limit=chk.get("evidence_limit", 50)))
            failing, bad = page["total"], page["rows"]
            pop = call(chk["population"]["tool"], dict(chk["population"]["args"], limit=1))["total"] \
                if "population" in chk else None
        else:
            pop, rows = _rows(call, chk["population"], chk.get("max_rows", MAX_ROWS))
            bad = [r for r in rows if matches(r, chk["fail_when"], as_of)]
            failing = len(bad)
    except Unavailable:
        res["status"] = "skipped"
        return res
    except Exception as e:  # a failing tool is an error, never a red
        res["detail"] = type(e).__name__
        return res
    metric = failing if chk["metric"] == "count" else (failing / pop if pop else 0.0)
    res.update(population=pop, failing=failing, metric=round(metric, 4),
               status="green" if metric <= chk["green_max"] else "amber" if metric <= chk["amber_max"] else "red")
    f = chk.get("evidence_field")
    if f:
        res["evidence"] = sorted(hashlib.sha256(str(r.get(f)).encode()).hexdigest()[:16] for r in bad if r.get(f))
    return res


def run_pack(pack, call, as_of):
    return {"pack": pack["pack"], "as_of": as_of, "results": [run_check(c, call, as_of) for c in pack["checks"]]}


def fixture_call(fixture):
    """A `call` that answers from a fixture: {"responses": [{"tool", "match": "substring of json args", "total", "rows"}]}."""
    def call(tool, args):
        key = json.dumps(args, sort_keys=True)
        for r in fixture["responses"]:
            if r["tool"] == tool and r.get("match", "") in key:
                if r.get("unavailable"):
                    raise Unavailable(tool)
                if r.get("error"):
                    raise RuntimeError(r["error"])
                return {"total": r["total"], "rows": r.get("rows", []), "next_cursor": None}
        raise Unavailable(f"no fixture for {tool} {key}")
    return call


if __name__ == "__main__":
    # usage: runner.py packs/x.json fixtures/x.json  -> results JSON
    pack, fx = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    json.dump(run_pack(pack, fixture_call(fx), fx.get("as_of", "2026-12-01")), sys.stdout, indent=1)
