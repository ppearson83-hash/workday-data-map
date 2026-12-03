#!/usr/bin/env python3
"""Run a health pack against a `call(tool, args) -> {"total": int, "rows": [dict, ...]}` function.
Stdlib only. The JS twin (runner.mjs) must agree on every fixture. Format: health/README.md."""
import datetime, hashlib, json, re, sys

MAX_ROWS = 2000


class Unavailable(Exception):
    """Raised by `call` when a tool is not available (gives status 'skipped')."""


class JoinTruncated(Exception):
    """The join query has more rows than max_rows: matching against part of it would give wrong results."""


class PopulationTruncated(Exception):
    """A fail_when check read fewer rows than the population has (max_rows): the failing count would be a lower bound."""


def _date(v):
    return datetime.date.fromisoformat(str(v)[:10])


def _texts(v):
    """The text of a field value: a string itself, an instance {descriptor, id} its descriptor, a list each item's."""
    out = []
    for x in (v if isinstance(v, list) else [v]):
        if isinstance(x, dict):
            x = x.get("descriptor")
        if isinstance(x, str):
            out.append(x)
    return out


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
    if op in ("text_contains", "text_not_contains"):  # a string, or an instance's descriptor (any item of a list)
        if not isinstance(want, str) or not want:
            raise ValueError("text_contains needs a non-empty string value")
        texts = _texts(v)  # no text at all (empty, an instance with no descriptor): neither op holds
        hit = any(want in t for t in texts)
        return bool(texts) and (hit if op == "text_contains" else not hit)
    if empty:
        return False
    if op == "gt":
        return float(v) > float(want)
    if op == "lt":
        return float(v) < float(want)
    if op == "older_than_days":
        return (_date(as_of) - _date(v)).days > int(want)
    if op == "has_id":  # a multi-instance field holds any of these ids (value: an id or a list of ids)
        return bool(_keys(v) & _keys(want))
    if op == "shares_id_with":  # two multi-instance fields of the row hold a common instance (value: the other field)
        return bool(_keys(v) & _keys(row.get(want)))
    raise ValueError(f"unknown op {op}")


_TOKEN = re.compile(r"\{\{as_of(?:-(\d+)d)?\}\}")
# A tenant's own ids and names (business process types, ledger accounts, a report owner) are never in a pack: the
# pack says {{tenant:<key>}} and the run fills it from a private setting (TH-034). A check whose setting is missing
# is skipped, never guessed. A value is an id or a name: letters, digits, _ . - only, so it cannot change a query.
_TENANT = re.compile(r"\{\{tenant:([a-z0-9_.]+)\}\}")
_SETTING = re.compile(r"(?!\.+\Z)[A-Za-z0-9_.-]{1,120}")  # always fullmatch ("$" lets a final newline through); not "." or ".."
_DESCRIBE = ("id", "title", "notes")


def tenant_keys(chk):
    """The tenant settings a check needs."""
    return sorted(set(_TENANT.findall(json.dumps({k: v for k, v in chk.items() if k not in _DESCRIBE}))))


def fill_tenant(chk, settings):
    """The check with every {{tenant:<key>}} filled from settings. Raises KeyError for a missing or unsafe value."""
    def get(m):
        v = (settings or {}).get(m.group(1))
        if not isinstance(v, str) or not _SETTING.fullmatch(v):
            raise KeyError(m.group(1))
        return v

    def fill(v):
        if isinstance(v, str):
            return _TENANT.sub(get, v)
        if isinstance(v, dict):
            return {k: fill(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fill(x) for x in v]
        return v
    return {k: (v if k in _DESCRIBE else fill(v)) for k, v in chk.items()}


def render(args, as_of):
    """Fill {{as_of}} and {{as_of-30d}} tokens in string args with ISO dates relative to the run date."""
    d0 = _date(as_of)
    sub = lambda m: (d0 - datetime.timedelta(days=int(m.group(1) or 0))).isoformat()
    def fill(v):
        if isinstance(v, str):
            return _TOKEN.sub(sub, v)
        if isinstance(v, dict):  # nested args, e.g. tenant_run_report params
            return {k: fill(x) for k, x in v.items()}
        return v
    return {k: fill(v) for k, v in args.items()}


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


def _key(v):
    """Join key of one value: an instance {descriptor, id} counts by its id. Strings and numbers are typed, so "1"
    never matches 1; None, "", booleans, lists and objects without an id give no key."""
    if isinstance(v, dict):
        v = v.get("id")
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, str):
        return "s:" + v
    if isinstance(v, (int, float)):
        return "n:" + (str(int(v)) if float(v).is_integer() else repr(float(v)))
    return None


def _keys(v):
    """Join keys of a field value; a list (multi-instance field) gives each item's key."""
    return {k for k in map(_key, v if isinstance(v, list) else [v]) if k is not None}


def _join_spec(j):
    ok = isinstance(j, dict) and isinstance(j.get("query"), dict) and isinstance(j["query"].get("tool"), str) \
        and isinstance(j["query"].get("args"), dict)
    on = j.get("on") if ok else None
    on = [on, on] if isinstance(on, str) else on
    how, prefix = (j.get("how", "inner"), j.get("prefix", "j_")) if ok else (None, None)
    if not (ok and isinstance(on, list) and len(on) == 2 and all(isinstance(f, str) for f in on)
            and how in ("inner", "left", "anti") and isinstance(prefix, str) and prefix):
        raise ValueError("join needs query {tool, args}, on [left, right], how inner|left|anti, non-empty prefix string")
    return j["query"], on[0], on[1], how, prefix


def _join(rows, chk, call, as_of):
    """Failing population rows after joining the join query's rows (README: Joins). One per population row at most."""
    q, lf, rf, how, prefix = _join_spec(chk["join"])
    total, right = _rows(call, dict(q, args=render(q["args"], as_of)), chk["join"].get("max_rows", chk.get("max_rows", MAX_ROWS)))
    if isinstance(total, bool) or not isinstance(total, int):
        raise TypeError(f"join query total must be an integer, got {total!r}")
    if total > len(right):
        raise JoinTruncated(f"join query has {total} rows, fetched {len(right)}")
    index = {}
    for i, r in enumerate(right):
        for k in _keys(r.get(rf)):
            index.setdefault(k, []).append(i)
    rule, bad = chk.get("fail_when"), []
    for row in rows:
        hits = sorted({i for k in _keys(row.get(lf)) for i in index.get(k, ())})
        if how == "anti":
            cands = [] if hits else [row]
        elif hits:
            cands = [{**row, **{prefix + k: v for k, v in right[i].items()}} for i in hits]
        else:
            cands = [row] if how == "left" else []
        hit = next((c for c in cands if rule is None or matches(c, rule, as_of)), None)
        if hit is not None:
            bad.append(hit)
    return bad


def run_check(chk, call, as_of, settings=None):
    need = tenant_keys(chk)
    if need:
        missing = [k for k in need if not (isinstance((settings or {}).get(k), str) and _SETTING.fullmatch(settings[k]))]
        if missing:
            return {"id": chk["id"], "status": "skipped", "metric": None, "population": None, "failing": None,
                    "evidence": [], "detail": "needs tenant setting " + ", ".join(missing)}
        chk = fill_tenant(chk, settings)
    chk = {k: (dict(v, args=render(v["args"], as_of)) if k in ("population", "failing") else v) for k, v in chk.items()}
    res = {"id": chk["id"], "status": "error", "metric": None, "population": None, "failing": None, "evidence": []}
    try:
        if "failing" in chk and "join" in chk:
            raise ValueError("join works on population rows (fail_when), not on a failing query")
        if "failing" in chk:
            page = call(chk["failing"]["tool"], dict(chk["failing"]["args"], limit=chk.get("evidence_limit", 50)))
            failing, bad = page["total"], page["rows"]
            pop = call(chk["population"]["tool"], dict(chk["population"]["args"], limit=1))["total"] \
                if "population" in chk else None
        else:
            pop, rows = _rows(call, chk["population"], chk.get("max_rows", MAX_ROWS))
            if isinstance(pop, (int, float)) and not isinstance(pop, bool) and pop > len(rows):
                raise PopulationTruncated(f"population has {pop} rows, fetched {len(rows)}")
            if "join" in chk:
                bad = _join(rows, chk, call, as_of)
            else:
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


def run_pack(pack, call, as_of, settings=None):
    return {"pack": pack["pack"], "as_of": as_of, "results": [run_check(c, call, as_of, settings) for c in pack["checks"]]}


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
    json.dump(run_pack(pack, fixture_call(fx), fx.get("as_of", "2026-12-01"), fx.get("tenant_settings")), sys.stdout, indent=1)
