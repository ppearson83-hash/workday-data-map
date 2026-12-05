"""Fields the Tenant Health packs read, per WQL data source (TH-026). Stdlib only.

The daily snapshot keeps only what it needs to see change; a hashed source (people, accounts) drops most fields.
To score health from the same snapshot, reduce also keeps the fields the packs select or test, but those fields
never take part in the diff (they move every day: age, unsubmitted hours). A personal-looking field is kept hashed
(empty stays empty), so only `is empty` / `is not empty` can be answered from it: a pack that compares its value
(= < >) is not answered from the snapshot at all, rather than answered wrongly from a hash.
"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "health"))


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _value_tests(x):
    """Fields a check tests by value in Python (fail_when rules, join keys): health/runner.py reads them from rows."""
    out = set()
    if isinstance(x, dict):
        if isinstance(x.get("field"), str) and x.get("op") not in ("empty", "not_empty"):
            out.add(x["field"])
            if x.get("op") == "shares_id_with" and isinstance(x.get("value"), str):
                out.add(x["value"])
        for k, v in x.items():
            if k == "on":
                out.update(_strings(v))
            out |= _value_tests(v)
    elif isinstance(x, list):
        for v in x:
            out |= _value_tests(v)
    return out


def pack_fields(packs=None):
    """{source alias: {"fields": set, "compared": set}} over every plain WQL select in the packs. `compared` are the
    fields a check tests by value (a WHERE with an operator, a fail_when rule, a join key), not just for emptiness."""
    import capture
    out = {}
    for pk in packs if packs is not None else capture.packs():
        for chk in pk.get("checks", []):
            tested = _value_tests({k: chk.get(k) for k in ("fail_when", "join")})
            for s in _strings(chk):
                if s.lstrip().upper().startswith("SELECT"):
                    ps = capture.parse_select(re.sub(r"\{\{[^}]*\}\}", '"x"', re.sub(r"([\"'])\{\{[^}]*\}\}\1", '"x"', s)))
                    if ps:
                        out.setdefault(ps[1][0], {"fields": set(), "compared": set()})["compared"].update(tested)
        for s in _strings(pk):
            if not s.lstrip().upper().startswith("SELECT"):
                continue
            q = re.sub(r"\{\{[^}]*\}\}", '"x"', re.sub(r"([\"'])\{\{[^}]*\}\}\1", '"x"', s))  # tenant settings and dates are literals by the time a pack runs
            ps = capture.parse_select(q)
            if not ps:
                continue
            fields, source, where = ps
            d = out.setdefault(source[0], {"fields": set(), "compared": set()})
            d["fields"].update(fields)
            cond = capture.parse_where(where) if where else None
            if where and not cond:  # a WHERE the bulk reader cannot evaluate: its words still name fields (counted as compared)
                words = {t for t in where if capture._FIELD.fullmatch(t) and t.upper() not in ("AND", "OR", "IS", "NOT", "EMPTY", "TRUE", "FALSE")}
                d["fields"].update(words)
                d["compared"].update(words)
            for f, op, _ in (cond[1] if cond else []):
                d["fields"].add(f)
                if op not in ("empty", "not_empty"):
                    d["compared"].add(f)
    return out
