#!/usr/bin/env python3
"""AI-029: write the owner decision pack (backlog/decisions/PACK.md) from the area files and backlog/decisions/.

    python3 backlog/tools/decision_pack.py            # write PACK.md
    python3 backlog/tools/decision_pack.py --check    # fail if PACK.md is out of date

Inputs
  backlog/areas/*.json          open_questions_for_owner: the open decisions (one per string)
  backlog/decisions/pack_meta.json
                                per open decision, keyed by area and the first 8 hex of the sha1 of its text:
                                default, default_on (date), reverse_cost, blocks (item ids it blocks directly);
                                plus "taken": decisions taken outside a decision record
  backlog/decisions/*.md        decision records; the first "Decided ... DATE" or "Signed off DATE" line
  backlog.json                  every item id, its status and depends_on

Fails when an open decision has no default, date or reverse cost, when a meta entry matches no open decision,
when a blocked id does not resolve, or when a decision is marked taken by default but no earlier committed
PACK.md showed it with that date.
"""
import glob, hashlib, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEC = os.path.join(ROOT, "backlog", "decisions")
OUT = os.path.join(DEC, "PACK.md")
OUT_JSON = os.path.join(DEC, "PACK.json")
ID = re.compile(r"\b[A-Z]{2,4}-\d{3}\b")
NAMES = {"ai-platform": "AI platform", "assessment": "Assessment", "data-map": "Data map", "finance": "Finance",
         "hr": "HR", "integration": "Integration engine", "psa": "PSA", "security": "Security",
         "tenant-health": "Tenant health"}


def key(area, text):
    return f"{area}#{hashlib.sha1(text.encode()).hexdigest()[:8]}"


def load():
    items = {i["id"]: i for i in json.load(open(os.path.join(ROOT, "backlog.json")))["items"]}
    open_qs = []
    for f in sorted(glob.glob(os.path.join(ROOT, "backlog", "areas", "*.json"))):
        a = json.load(open(f))
        area = os.path.basename(f)[:-5]
        for q in a.get("open_questions_for_owner", []):
            open_qs.append({"area": area, "text": q, "key": key(area, q)})
    meta = json.load(open(os.path.join(DEC, "pack_meta.json")))
    return items, open_qs, meta


def dependents(items):
    """item id -> ids of items that depend on it (depends_on may hold 'area: ID' strings)."""
    rev = {}
    for i in items.values():
        if i.get("status") == "done":
            continue
        for d in i.get("depends_on", []):
            for dep in ID.findall(d):
                rev.setdefault(dep, set()).add(i["id"])
    return rev


def blocked(direct, rev):
    seen, stack = set(direct), list(direct)
    while stack:
        for n in rev.get(stack.pop(), ()):
            if n not in seen:
                seen.add(n); stack.append(n)
    return seen


def taken_records():
    rows = []
    for f in sorted(glob.glob(os.path.join(DEC, "*.md"))):
        name = os.path.basename(f)
        if name == "PACK.md":
            continue
        text = open(f).read()
        title = text.splitlines()[0].lstrip("# ").strip()
        m = re.search(r"(Decided|Signed off)[^\n]*?(\d{4}-\d{2}-\d{2})([^\n]*)", text)
        if not m:
            raise SystemExit(f"{name}: no 'Decided on YYYY-MM-DD' or 'Signed off YYYY-MM-DD' line")
        how = "standing approval" if "standing approval" in m.group(0) + text[m.end():m.end() + 200] else "owner"
        rows.append({"what": title, "on": m.group(2), "how": how, "where": f"[{name}]({name})"})
    return rows


def earlier_pack_shows(k, date):
    try:
        log = subprocess.run(["git", "log", "-p", "--", "backlog/decisions/PACK.md"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return False
    # PACK.md prints the key and the default date on one line ("Taken by default on DATE (key)")
    return any(f"Taken by default on {date} ({k})" in line for line in log.splitlines() if line.startswith("+"))


def build():
    items, open_qs, meta = load()
    errors, rev = [], dependents(items)
    known = {q["key"] for q in open_qs}
    for k in meta["open"]:
        if k not in known:
            errors.append(f"pack_meta.json: {k} matches no open question (its text changed or it was closed)")
    rows = []
    for q in open_qs:
        m = meta["open"].get(q["key"])
        if not m:
            errors.append(f"{q['key']}: no entry in pack_meta.json ({q['text'][:70]}...)"); continue
        for f in ("default", "default_on", "reverse_cost", "blocks"):
            if not m.get(f):
                errors.append(f"{q['key']}: missing {f}")
        bad = [b for b in m.get("blocks", []) if b not in items]
        if bad:
            errors.append(f"{q['key']}: blocks ids not in backlog.json: {bad}")
        direct = [b for b in m.get("blocks", []) if b in items and items[b].get("status") != "done"]
        allb = blocked(direct, rev)
        rows.append({**q, **m, "direct": sorted(direct), "all": sorted(allb)})
    taken = taken_records()
    for t in meta.get("taken", []):
        if t["how"] == "default" and not earlier_pack_shows(t["key"], t["on"]):
            errors.append(f"taken by default: {t['key']} on {t['on']} was never shown in an earlier committed PACK.md")
        taken.append(t)
    if errors:
        raise SystemExit("decision pack:\n  " + "\n  ".join(errors))
    rows.sort(key=lambda r: (-len(r["all"]), r["default_on"], r["key"]))
    return rows, sorted(taken, key=lambda t: (t["on"], t["what"]))


def short(text, n=230):
    text = re.sub(r"\s+", " ", text)
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " ..."


def render(rows, taken):
    L = ["# Owner decision pack", "",
         "Generated by `python3 backlog/tools/decision_pack.py` from `backlog/areas/*.json` and `backlog/decisions/`. "
         "Do not edit by hand: change the question in its area file and its default in `backlog/decisions/pack_meta.json`.", "",
         f"{len(rows)} open decisions, ranked by how many backlog items each one blocks (directly, and through "
         "`depends_on`). Each is taken with its default on the date shown unless the owner answers first. "
         "Reply with the decision id and your answer.", "",
         "## Open", ""]
    for n, r in enumerate(rows, 1):
        L += [f"**{n}. {NAMES.get(r['area'], r['area'])}: {short(r['text'])}** `{r['key']}`",
              f"- Default: {r['default']}",
              f"- Taken by default on {r['default_on']} ({r['key']}). Cost to reverse: {r['reverse_cost']}",
              f"- Blocks {len(r['all'])} open items. Directly: {', '.join(r['direct']) or 'none open'}. "
              f"Through depends_on: {len(r['all']) - len(r['direct'])} more (every id in PACK.json)",
              ""]
    L += ["## Already taken", "", "| Date | Decision | Taken by | Record |", "|---|---|---|---|"]
    for t in taken:
        how = {"owner": "owner", "standing approval": "standing approval", "default": "default (shown earlier in this pack)"}[t["how"]]
        L.append(f"| {t['on']} | {t['what']} | {how} | {t['where']} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    rows, taken = build()
    text = render(rows, taken)
    data = json.dumps({"open": [{k: r[k] for k in ("key", "area", "text", "default", "default_on", "reverse_cost", "direct", "all")}
                                for r in rows], "taken": taken}, indent=1) + "\n"
    if "--check" in sys.argv:
        if any(not os.path.exists(f) or open(f).read() != t for f, t in ((OUT, text), (OUT_JSON, data))):
            raise SystemExit("backlog/decisions/PACK.md or PACK.json is out of date: run python3 backlog/tools/decision_pack.py")
        print(f"decision pack up to date: {len(rows)} open, {len(taken)} taken")
    else:
        open(OUT, "w").write(text)
        open(OUT_JSON, "w").write(data)
        print(f"wrote backlog/decisions/PACK.md: {len(rows)} open, {len(taken)} taken")
