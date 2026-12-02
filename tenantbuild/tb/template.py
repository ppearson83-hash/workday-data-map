"""Simplified load templates (TB-003). Stdlib only.

A template (tenantbuild/templates/<object>.json) lists plain-named columns with their rules. A customer fills a CSV
whose header uses the column labels (or names); read() checks every row and returns clean values or row errors.
Nothing is guessed: a value that fails a rule rejects its row with the reason, and the rest of the file still loads.

Template fields: key is one column name, or a list of names that identify a row together (joined with ' | ').
Column fields: name, label, required, max, pattern, default, list (several values split on ;), values (plain label ->
Workday ID; a value not in the map is kept as written when the column also has `ref`, otherwise rejected), ref (the
Workday reference ID type the value is sent as), type (text | bool | date), help, example.
"""
import csv, datetime, io, json, os, re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRUE, FALSE = {"yes", "y", "true", "1"}, {"no", "n", "false", "0", ""}


def load(obj):
    return json.load(open(os.path.join(HERE, "templates", f"{obj}.json")))


def keys(t):
    """The key column name(s): one name, or a list when a row is identified by several columns together."""
    return t["key"] if isinstance(t["key"], list) else [t["key"]]


def row_key(t, vals):
    parts = [vals.get(k) for k in keys(t)]
    return " | ".join(parts) if all(parts) else None


def blank_csv(t):
    """Header plus one example row: what a customer downloads to fill in."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c["label"] for c in t["columns"]])
    w.writerow([c.get("example", "") for c in t["columns"]])
    return buf.getvalue()


def guide_md(t):
    """A column guide a person can read next to the CSV."""
    L = [f"# {t['title']} template", "", t.get("about", ""), "",
         f"Loads through `{t['operation']}`. Key column: {' + '.join(c['label'] for k in keys(t) for c in t['columns'] if c['name'] == k)}.", "",
         "| Column | Required | Rules | Help |", "|---|---|---|---|"]
    for c in t["columns"]:
        rules = []
        if c.get("max"): rules.append(f"at most {c['max']} characters")
        if c.get("pattern"): rules.append(f"matches `{c['pattern']}`")
        if c.get("values"): rules.append("one of " + ", ".join(c["values"]))
        if c.get("list"): rules.append("several allowed, separated by ;")
        if c.get("type") == "bool": rules.append("yes or no")
        if c.get("default"): rules.append(f"default {c['default']}")
        L.append(f"| {c['label']} | {'yes' if c.get('required') else 'no'} | {'; '.join(rules)} | {c.get('help', '')} |")
    L += ["", *[f"- {n}" for n in t.get("notes", [])], ""]
    return "\n".join(L)


def _one(c, raw):
    """Clean one value; returns (value, error)."""
    v = raw.strip()
    if c.get("type") == "bool":
        lv = v.lower()
        if lv in TRUE: return True, None
        if lv in FALSE: return False, None
        return None, f"{c['label']}: '{v}' is not yes or no"
    if c.get("type") == "date" and v:
        try:
            datetime.date.fromisoformat(v)
        except ValueError:
            return None, f"{c['label']}: '{v}' is not a date (YYYY-MM-DD)"
    if c.get("max") and len(v) > c["max"]:
        return None, f"{c['label']}: longer than {c['max']} characters"
    vals = c.get("values")
    if vals:
        folded = {k.lower(): x for k, x in vals.items()} | {x.lower(): x for x in vals.values()}
        if v.lower() in folded:
            return folded[v.lower()], None
        if not c.get("ref"):
            return None, f"{c['label']}: '{v}' is not one of {', '.join(vals)}"
    if c.get("pattern") and v and not re.fullmatch(c["pattern"], v):
        return None, f"{c['label']}: '{v}' does not match the rule {c['pattern']}"
    return v, None


def read(t, text):
    """Returns (rows, rejects). rows: [{'line', 'values': {name: value}}]; rejects: [{'line', 'key', 'errors'}]."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, [])
    by_label = {c["label"].lower(): c for c in t["columns"]} | {c["name"].lower(): c for c in t["columns"]}
    cols, unknown = [], []
    for h in header:
        c = by_label.get(h.strip().lower())
        cols.append(c)
        if c is None and h.strip():
            unknown.append(h.strip())
    missing = [c["label"] for c in t["columns"] if c.get("required") and c not in cols]
    if unknown or missing:
        raise ValueError("header: " + "; ".join(
            ([f"unknown column(s) {', '.join(unknown)}"] if unknown else []) +
            ([f"missing required column(s) {', '.join(missing)}"] if missing else [])))
    rows, rejects, seen = [], [], {}
    for n, rec in enumerate(reader, start=2):
        if not any(x.strip() for x in rec):
            continue
        raw = {c["name"]: (rec[i] if i < len(rec) else "") for i, c in enumerate(cols) if c}
        vals, errs = {}, []
        for c in t["columns"]:
            r = raw.get(c["name"], "")
            if not r.strip() and c.get("default") is not None:
                r = c["default"]
            if not r.strip():
                if c.get("required"):
                    errs.append(f"{c['label']}: required")
                vals[c["name"]] = [] if c.get("list") else None
                continue
            if c.get("list"):
                out = []
                for part in [p for p in r.split(";") if p.strip()]:
                    v, e = _one(c, part)
                    (errs.append(e) if e else out.append(v))
                vals[c["name"]] = out
            else:
                v, e = _one(c, r)
                if e: errs.append(e)
                vals[c["name"]] = v
        key = row_key(t, vals)
        if key and key in seen:
            errs.append(f"duplicate key {key} (also on line {seen[key]})")
        if key:
            seen.setdefault(key, n)
        (rejects.append({"line": n, "key": key, "errors": errs}) if errs else rows.append({"line": n, "values": vals}))
    return rows, rejects
