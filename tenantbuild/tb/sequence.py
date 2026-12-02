"""Check the package menu's order against the tenant's own build sequence (TB-013). Stdlib only, no tenant access.

Each catalogue step names the Workday implementation types it loads ("implementation_types", names only). Two private
inputs say in what order Workday builds those types, and neither is ever committed (both are Workday-derived and read
from a tenant):
  --types DIR   a capture run of the implementationTypes data source (capture/requests/0032-*), read by API. Its
                "Precedes Implementation Type" and "Type Is Preceded By" fields are hard rules: a type must exist before
                the types it precedes. When two steps' types reach each other through the rules (Workday has a few
                loops), neither binds, and the report lists the pair under "loops".
  --suite CSV   the tenant's implementation suite tasks in load order (columns suite, component; one row per task),
                the source of the Tenant Build Sequence report. Its order is advice: a pair counts as out of order only
                when every suite that holds both types disagrees with the menu.
The menu orders step a before step b when they sit in one package with a first, or when b's package depends (directly
or not) on a's. Steps in unrelated packages are unordered and never conflict.

Output (names and step ids only, safe to publish): hard rules the menu breaks, suite orders it disagrees with that no
catalogue "sequence_exceptions" entry explains, hard rules between unordered packages, exceptions the suites no longer back (stale) or cannot speak to
(unchecked), loops, and types neither input knows. Exit 1 on broken or unordered hard rules, unexplained suite
differences or stale exceptions.

  python3 -m tb.sequence --types <capture run dir> [--suite <tasks.csv>] [--out report.json]
"""
import collections, csv, glob, gzip, json, re, sys
from .runner import catalogue

EOL = re.compile(r"\s*\((?:End of Life|Do Not Use)[^)]*\)", re.I)


def norm(name):
    return EOL.sub("", name or "").strip()


def _desc(x):
    if isinstance(x, dict):
        return x.get("descriptor")
    if isinstance(x, list):
        return [_desc(i) for i in x]
    return x


def load_types(run_dir):
    """Hard precedence edges {type: {types it must come before}} from a capture run (parts split by field, so rows are
    joined on workdayID first)."""
    rows = collections.defaultdict(dict)
    files = sorted(glob.glob(f"{run_dir}/*implementation_types.*.jsonl.gz"))
    if not files:
        raise SystemExit(f"no implementation_types parts in {run_dir}")
    for f in files:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                rows[r["workdayID"]].update(r)
    edges = collections.defaultdict(set)
    for r in rows.values():
        a = norm(_desc(r.get("instance1")))
        for b in _desc(r.get("precedesImplementationType") or []):
            edges[a].add(norm(b))
        for b in _desc(r.get("typeIsPrecededBy") or []):
            edges[norm(b)].add(a)
    known = {norm(_desc(r.get("instance1"))) for r in rows.values()}
    return edges, known


def load_suites(path):
    """{suite: {type: first position}} from the suite task list, in file order."""
    pos = collections.defaultdict(dict)
    with open(path, encoding="utf-8") as fh:
        for i, r in enumerate(csv.DictReader(fh)):
            pos[r["suite"]].setdefault(norm(r["component"]), i)
    return pos


def _reach(edges):
    memo = {}

    def go(s):
        if s not in memo:
            seen, st = set(), [s]
            while st:
                for y in edges.get(st.pop(), ()):
                    if y not in seen:
                        seen.add(y); st.append(y)
            memo[s] = seen
        return memo[s]
    return go


def menu_steps(cat):
    return [(p["id"], i, f'{p["id"]}.{s["id"]}', [norm(t) for t in s.get("implementation_types", [])])
            for p in cat["packages"] for i, s in enumerate(p["steps"])]


def menu_before(cat):
    deps = {p["id"]: set(p["depends_on"]) for p in cat["packages"]}
    up = {}

    def ancestors(pid):
        if pid not in up:
            up[pid] = set()
            for d in deps.get(pid, ()):
                up[pid] |= {d} | ancestors(d)
        return up[pid]

    def before(a, b):
        (pa, ia, *_), (pb, ib, *_) = a, b
        return ia < ib if pa == pb else pa in ancestors(pb)
    return before


def check(cat, edges=None, known=None, suites=None):
    steps = [s for s in menu_steps(cat) if s[3]]
    before = menu_before(cat)
    reach = _reach(edges or {})
    exc = {(e["before"], e["after"]) for e in cat.get("sequence_exceptions", [])}
    rep = {"hard_broken": [], "suite_differs": [], "explained": [], "hard_unordered": [], "unknown_types": [], "loops": []}
    names = set(known or ()) | {t for p in (suites or {}).values() for t in p}
    for s in steps:
        rep["unknown_types"] += [{"step": s[2], "type": t} for t in s[3] if names and t not in names]

    def fwd(a, b):
        return any(tb in reach(ta) for ta in a[3] for tb in b[3])

    def hard(a, b):   # some type of a must precede some type of b, and no type of b must precede a type of a
        return fwd(a, b) and not fwd(b, a)

    for a in steps:
        for b in steps:
            if a is not b and a[2] < b[2] and fwd(a, b) and fwd(b, a):   # reported, never silently dropped
                rep["loops"].append({"steps": [a[2], b[2]], "note": "precedence rules loop between these steps' types, so neither binds"})
            if a is b or not hard(a, b):
                continue
            if before(b, a):
                rep["hard_broken"].append({"first": a[2], "then": b[2], "rule": "precedes (API)"})
            elif not before(a, b):
                rep["hard_unordered"].append({"first": a[2], "then": b[2]})
    seen = set()
    for a in steps:
        for b in steps:
            if a is b or not before(a, b) or hard(a, b) or hard(b, a):
                continue
            votes = [min(p[t] for t in a[3] if t in p) > min(p[t] for t in b[3] if t in p)
                     for p in (suites or {}).values()
                     if any(t in p for t in a[3]) and any(t in p for t in b[3])]
            if votes:
                seen.add((a[2], b[2]))
            if votes and all(votes):
                row = {"menu_first": a[2], "workday_first": b[2]}
                rep["explained" if (a[2], b[2]) in exc else "suite_differs"].append(row)
    used = {(r["menu_first"], r["workday_first"]) for r in rep["explained"]}
    # stale: the suites now hold both types and some suite agrees with the menu; unchecked: no suite holds both
    rep["stale_exceptions"] = sorted(f"{x} before {y}" for x, y in (exc - used) & seen) if suites else []
    rep["unchecked_exceptions"] = sorted(f"{x} before {y}" for x, y in exc - used - seen) if suites else []
    rep["ok"] = not (rep["hard_broken"] or rep["suite_differs"] or rep["hard_unordered"] or rep["stale_exceptions"])
    return rep


def main(argv):
    args, rest = {}, list(argv[1:])
    while rest:
        flag = rest.pop(0)
        if flag not in ("--types", "--suite", "--out") or not rest or rest[0].startswith("--"):
            print(__doc__); return 2
        args[flag] = rest.pop(0)
    if "--types" not in args:
        print(__doc__); return 2
    edges, known = load_types(args["--types"])
    suites = load_suites(args["--suite"]) if "--suite" in args else None
    rep = check(catalogue(), edges, known, suites)
    out = json.dumps(rep, indent=1)
    if "--out" in args:
        with open(args["--out"], "w") as fh:
            fh.write(out + "\n")
    print(out)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
