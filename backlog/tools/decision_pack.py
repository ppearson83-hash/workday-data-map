#!/usr/bin/env python3
"""AI-029: build the owner decision pack.

Reads every open_questions_for_owner line in backlog/areas/*.json, the defaults in backlog/decisions/register.json
and the decision records in backlog/decisions/*.md, and writes:
  backlog/decisions/PACK.md    the pack, readable in one sitting (no decision over six lines)
  backlog/decisions/pack.json  the same, for the status page and other tools
  backlog/decisions/pack.html  the same, on the shared design system (open it through `npm run local`)

Each decision is ranked by how many unfinished backlog items it blocks, directly (ids named in the question or
listed in the register) and through depends_on. The command fails when a question has no register entry, an entry
lacks a default, a date or a reversal cost, an id does not resolve, or a decision is marked taken by default without
an earlier committed pack having shown it with that date.

  python3 backlog/tools/decision_pack.py           write the pack
  python3 backlog/tools/decision_pack.py --check   fail if the committed pack is stale
"""
import html
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AREAS = ROOT / "backlog" / "areas"
DEC = ROOT / "backlog" / "decisions"
REGISTER = DEC / "register.json"
OUT_MD, OUT_JSON, OUT_HTML = DEC / "PACK.md", DEC / "pack.json", DEC / "pack.html"
ID_RE = re.compile(r"\b([A-Z]{2,4}-\d{3})\b")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_LINES = 6


class PackError(Exception):
    pass


def load_items():
    items, questions = {}, []
    for f in sorted(AREAS.glob("*.json")):
        area = json.loads(f.read_text())
        for it in area.get("items", []):
            items[it["id"]] = it
        for i, q in enumerate(area.get("open_questions_for_owner", []), 1):
            questions.append({"key": f"{f.stem}#{i}", "area": f.stem, "question": q})
    return items, questions


def dependents(items):
    rev = defaultdict(set)
    for iid, it in items.items():
        for dep in it.get("depends_on", []) or []:
            rev[dep].add(iid)
    return rev


def blocked_by(direct, items, rev):
    """Unfinished items held up by a decision: the direct ones plus everything that depends on them, transitively."""
    seen, stack = set(), [i for i in direct if items[i].get("status") != "done"]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        # A finished item cannot be held up, so nothing is counted through it.
        stack.extend(d for d in rev.get(cur, ()) if items[d].get("status") != "done")
    return sorted(i for i in seen if items[i].get("status") != "done")


def cycles(items):
    """depends_on loops (Tarjan's strongly connected components of two or more items). They inflate every count
    that passes through them, so the pack lists them for the backlog thread to break."""
    index, low, on, stack, out, n = {}, {}, set(), [], [], [0]
    sys.setrecursionlimit(10000)

    def visit(v):
        index[v] = low[v] = n[0]; n[0] += 1; stack.append(v); on.add(v)
        for w in items[v].get("depends_on", []) or []:
            if w not in items:
                continue
            if w not in index:
                visit(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))

    for v in sorted(items):
        if v not in index:
            visit(v)
    return sorted(out)


def previous_pack():
    """Every committed version of pack.json, newest first, as {key: [decision, ...]}. Used to prove a decision
    marked 'taken by default' was shown open with that take_by date in some earlier committed pack."""
    seen = defaultdict(list)
    try:
        revs = subprocess.run(["git", "log", "--format=%H", "--", "backlog/decisions/pack.json"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout.split()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {}
    for rev in revs:
        try:
            out = subprocess.run(["git", "show", f"{rev}:backlog/decisions/pack.json"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
            for d in json.loads(out).get("decisions", []):
                seen[d["key"]].append(d)
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
    return dict(seen)


def earlier_records():
    """Decisions already written up in backlog/decisions/*.md, with date and who took them (roles, not names)."""
    out = []
    for f in sorted(DEC.glob("*.md")):
        if f.name == "PACK.md":
            continue
        text = f.read_text()
        title = text.splitlines()[0].lstrip("# ").strip()
        m = re.search(r"\*\*((?:Decided|Written|Signed off)[^*]+)\*\*", text)
        if not m:
            raise PackError(f"{f.name}: no bold '**Decided ...**' or '**Signed off ...**' line saying when and by whom")
        line = m.group(1)
        date = DATE_RE.search(line)
        if not date:
            raise PackError(f"{f.name}: the Decided line has no date")
        by = "standing approval" if "standing approval" in line else "owner"
        signed = re.search(r"(?:Decided|Signed off)[^0-9]*(\d{4}-\d{2}-\d{2})", line)
        date = signed or date
        out.append({"record": f.name, "title": title, "taken_on": date.group(1) if signed else date.group(0), "taken_by": by})
    return out


def build():
    items, questions = load_items()
    reg = json.loads(REGISTER.read_text())
    entries = reg["decisions"]
    rev = dependents(items)
    prev = previous_pack()
    errors = []

    # Match each open question to its register entry by area and opening words, not by position, so the backlog
    # thread can reorder or remove questions. A reworded opening fails loudly instead of pairing with the wrong default.
    matched, pairs = set(), []
    for q in questions:
        hits = [k for k, e in entries.items() if k.split("#")[0] == q["area"] and e.get("starts") and q["question"].startswith(e["starts"])]
        if len(hits) != 1:
            errors.append(f"{q['area']}: {len(hits)} register entries match the question {q['question'][:70]!r}; it needs exactly one")
            continue
        if hits[0] in matched:
            errors.append(f"{hits[0]}: matches more than one question; the second is {q['question'][:70]!r}")
            continue
        matched.add(hits[0])
        pairs.append((hits[0], q["question"], q["area"]))
    # A question taken and then moved out of the area files stays in the pack as taken, from the text kept in the register.
    for k in sorted(set(entries) - matched):
        e = entries[k]
        if e.get("status") == "taken" and e.get("question"):
            pairs.append((k, e["question"], k.split("#")[0]))
        else:
            why = "is open" if e.get("status") != "taken" else "is taken but keeps no 'question' text"
            errors.append(f"register.json has {k}, which {why} and is no longer a question in backlog/areas")

    decisions = []
    for key, question, area in pairs:
        e = entries[key]
        q = {"key": key, "question": question, "area": area}
        if e.get("question") and e["question"] != question:
            errors.append(f"{key}: the question text kept in register.json differs from backlog/areas; update it")
        for field in ("default", "take_by", "reverse", "short"):
            if not str(e.get(field, "")).strip():
                errors.append(f"{q['key']}: missing {field}")
        if e.get("take_by") and not DATE_RE.fullmatch(e["take_by"]):
            errors.append(f"{q['key']}: take_by must be YYYY-MM-DD")
        status = e.get("status")
        if status not in ("taken", "owner"):
            errors.append(f"{q['key']}: status must be 'taken' or 'owner'")
        if status == "taken":
            if e.get("taken_by") not in ("owner", "standing approval", "default"):
                errors.append(f"{q['key']}: taken_by must be owner, standing approval or default")
            if not DATE_RE.fullmatch(str(e.get("taken_on", ""))):
                errors.append(f"{q['key']}: taken_on must be YYYY-MM-DD")
            if e.get("taken_by") == "default":
                shown = any(p.get("status") == "owner" and p.get("take_by") == e.get("take_by") for p in prev.get(q["key"], []))
                if not shown or e["taken_on"] < e["take_by"]:
                    errors.append(f"{q['key']}: taken by default, but no earlier committed pack showed it open with take_by {e.get('take_by')}")
        if e.get("record") and not (DEC / e["record"]).exists():
            errors.append(f"{q['key']}: record {e['record']} does not exist in backlog/decisions/")
        if status == "owner" and not e.get("owner_reason"):
            errors.append(f"{q['key']}: kept for the owner but no owner_reason")

        named = ID_RE.findall(q["question"])
        direct = list(dict.fromkeys(named + e.get("blocks", [])))
        unknown = [i for i in direct if i not in items]
        if unknown:
            errors.append(f"{q['key']}: unknown item ids {unknown}")
            continue
        blocked = blocked_by(direct, items, rev)
        decisions.append({
            "key": q["key"], "area": q["area"], "short": e.get("short", ""), "question": q["question"],
            "default": e.get("default", ""), "take_by": e.get("take_by", ""), "reverse": e.get("reverse", ""),
            "status": status, "taken_on": e.get("taken_on"), "taken_by": e.get("taken_by"),
            "owner_reason": e.get("owner_reason"), "record": e.get("record"),
            "direct": sorted(i for i in direct if items[i].get("status") != "done"),
            "blocks": blocked, "blocks_count": len(blocked),
        })

    if errors:
        raise PackError("\n".join(errors))

    rank = lambda d: (-d["blocks_count"], -len(d["direct"]), d["key"])
    owner = sorted([d for d in decisions if d["status"] == "owner"], key=rank)
    taken = sorted([d for d in decisions if d["status"] == "taken"], key=rank)
    return {
        "standing_approval": reg.get("standing_approval", ""),
        "counts": {"questions": len(questions), "decisions": len(decisions), "needs_owner": len(owner), "taken": len(taken),
                   "items_blocked_by_open": len(set().union(*[set(d["blocks"]) for d in owner])) if owner else 0},
        "decisions": owner + taken,
        "earlier": [r for r in earlier_records() if r["record"] not in {d.get("record") for d in decisions}],
        "dependency_loops": cycles(items),
    }


def _ids(ids, limit=8):
    return ", ".join(ids[:limit]) + (f" and {len(ids) - limit} more" if len(ids) > limit else "")


def render_md(pack):
    c = pack["counts"]
    out = ["# Owner decision pack", "",
           "Generated by `backlog/tools/decision_pack.py` from `backlog/areas/*.json`, `backlog/decisions/register.json` and the records in this folder. Do not edit.", "",
           f"{c['decisions']} owner decisions: **{c['needs_owner']} need you**, {c['taken']} were taken under standing approval or by you. "
           f"The {c['needs_owner']} open ones hold up {c['items_blocked_by_open']} unfinished items.", "",
           f"Standing approval: {pack['standing_approval']}", ""]

    def block(d, open_):
        lines = [f"### {d['short']} ({d['key']})",
                 f"- **Blocks {d['blocks_count']}** ({len(d['direct'])} directly: {_ids(d['direct']) or 'none'})",
                 f"- **Default**: {d['default']}"]
        if open_:
            lines.append(f"- **Taken by default on {d['take_by']}** unless you say otherwise. Kept for you: {d['owner_reason']}")
        else:
            who = "you" if d["taken_by"] == "owner" else "standing approval" if d["taken_by"] == "standing approval" else "default"
            lines.append(f"- **Taken {d['taken_on']} by {who}**" + (f", see {d['record']}" if d.get("record") else ""))
        lines.append(f"- **Cost to reverse**: {d['reverse']}")
        if len(lines) > MAX_LINES:
            raise PackError(f"{d['key']} takes {len(lines)} lines; the pack allows {MAX_LINES}")
        return lines + [""]

    needs = [d for d in pack["decisions"] if d["status"] == "owner"]
    taken = [d for d in pack["decisions"] if d["status"] == "taken"]
    out += ["## Needs you, ranked by what it blocks", ""]
    for d in needs:
        out += block(d, True)
    out += ["## Taken, ranked by what it blocks", ""]
    for d in taken:
        out += block(d, False)
    out += ["## Decisions recorded earlier", "", "| Decision | Taken | By |", "|---|---|---|"]
    for r in pack["earlier"]:
        out.append(f"| [{r['title']}]({r['record']}) | {r['taken_on']} | {'you' if r['taken_by'] == 'owner' else 'standing approval'} |")
    if pack["dependency_loops"]:
        out += ["", "## Dependency loops to break", "",
                "These items depend on each other in a circle, so every count that reaches them includes the whole loop. The backlog thread should break them.", ""]
        out += [f"- {', '.join(loop)}" for loop in pack["dependency_loops"]]
    return "\n".join(out) + "\n"


def render_html(pack):
    e = html.escape
    c = pack["counts"]
    top = max([d["blocks_count"] for d in pack["decisions"]] + [1])

    def card(d):
        open_ = d["status"] == "owner"
        status = "warning" if open_ else "good"
        badge = f'<span class="ds-badge ds-badge--{status}">{"Needs you" if open_ else "Taken"}</span>'
        when = (f"Taken by default on <b>{e(d['take_by'])}</b> unless you say otherwise. {e(d['owner_reason'])}" if open_
                else f"Taken <b>{e(d['taken_on'])}</b> by {'you' if d['taken_by'] == 'owner' else e(d['taken_by'])}")
        return f"""<article class="ds-insight ds-insight--{status}">
<div class="ds-insight__head">{badge}<span class="ds-tag ds-tag--plain">{e(d['area'])}</span><span class="ds-insight__id">{e(d['key'])}</span>
<h3 class="ds-insight__title">{e(d['short'])}</h3></div>
<div class="ds-insight__body">
<div class="ds-insight__part"><span class="ds-insight__label">The question</span><p>{e(d['question'])}</p></div>
<div class="ds-insight__part ds-insight__part--why"><span class="ds-insight__label">Why it matters</span><p>Blocks {d['blocks_count']} unfinished item{'s' if d['blocks_count'] != 1 else ''}, {len(d['direct'])} directly: {e(_ids(d['direct'])) or 'none'}.</p><p>Cost to reverse: {e(d['reverse'])}</p></div>
<div class="ds-insight__part ds-insight__part--do"><span class="ds-insight__label">Default</span><p>{e(d['default'])}</p></div>
</div><div class="ds-insight__foot"><span>{when}</span></div></article>"""

    def bars(ds_):
        return "".join(
            f'<li class="ds-bar" tabindex="0" data-tip="{e(d["short"])}: blocks {d["blocks_count"]}"><span class="ds-bar__label">{e(d["short"])}</span>'
            f'<svg aria-hidden="true">{f"""<rect class="ds-s{"warning" if d["status"] == "owner" else "1"}" x="0" y="0" width="{round(100 * d["blocks_count"] / top, 2)}%" height="100%" rx="4"/>""" if d["blocks_count"] else ""}</svg>'
            f'<span class="ds-bar__value">{d["blocks_count"]}</span></li>' for d in ds_)

    needs = [d for d in pack["decisions"] if d["status"] == "owner"]
    taken = [d for d in pack["decisions"] if d["status"] == "taken"]
    earlier = "".join(f"<tr><td>{e(r['title'])}</td><td>{e(r['taken_on'])}</td><td>{'You' if r['taken_by'] == 'owner' else 'Standing approval'}</td></tr>" for r in pack["earlier"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Owner decision pack</title>
<link rel="stylesheet" href="../../design/dist/design.css"><script src="../../design/dist/ui.js" defer></script></head>
<body class="ds"><main class="ds-page">
<section class="ds-hero"><span class="ds-eyebrow">Platform · Owner decision pack · generated, do not edit</span>
<h1 class="ds-title">{c['needs_owner']} decisions need you</h1>
<p class="ds-lede">They hold up {c['items_blocked_by_open']} unfinished items. The other {c['taken']} were taken under your standing approval or by you, each with its default and what it costs to reverse.</p>
<p class="ds-meta">{e(pack['standing_approval'])}</p></section>
<div class="ds-grid ds-grid--stats">
<div class="ds-stat"><span class="ds-stat__label">Need you</span><span class="ds-stat__value">{c['needs_owner']}</span><span class="ds-stat__note">Money, pay, invoices, legal or your own account</span></div>
<div class="ds-stat"><span class="ds-stat__label">Taken</span><span class="ds-stat__value">{c['taken']}</span><span class="ds-stat__note">Reversible, with the cost stated</span></div>
<div class="ds-stat"><span class="ds-stat__label">Items held up</span><span class="ds-stat__value">{c['items_blocked_by_open']}</span><span class="ds-stat__note">By the decisions that need you</span></div>
</div>
<section class="ds-section"><div class="ds-section__head"><h2>Needs you, ranked by what it blocks</h2></div>
<figure class="ds-chart ds-card"><figcaption class="ds-chart__head"><span class="ds-chart__title">Unfinished items each open decision blocks</span><span class="ds-chart__sub">Directly and through depends_on</span></figcaption><ul class="ds-bars">{bars(needs)}</ul></figure>
<div class="ds-stack">{''.join(card(d) for d in needs)}</div></section>
<section class="ds-section"><div class="ds-section__head"><h2>Taken, ranked by what it unblocked</h2></div>
<div class="ds-stack">{''.join(card(d) for d in taken)}</div></section>
<section class="ds-section"><div class="ds-section__head"><h2>Decisions recorded earlier</h2></div>
<div class="ds-table-wrap"><table class="ds-table"><thead><tr><th>Decision</th><th>Taken</th><th>By</th></tr></thead><tbody>{earlier}</tbody></table></div></section>
<footer class="ds-footer">Generated by backlog/tools/decision_pack.py from backlog/areas and backlog/decisions/register.json.</footer>
</main></body></html>
"""


def outputs(pack):
    return {OUT_MD: render_md(pack), OUT_JSON: json.dumps(pack, indent=2, ensure_ascii=False) + "\n", OUT_HTML: render_html(pack)}


def main(argv):
    try:
        pack = build()
    except PackError as err:
        print(f"decision pack: {err}", file=sys.stderr)
        return 1
    files = outputs(pack)
    if "--check" in argv:
        stale = [p.name for p, body in files.items() if not p.exists() or p.read_text() != body]
        if stale:
            print(f"decision pack is stale ({', '.join(stale)}). Run: python3 backlog/tools/decision_pack.py", file=sys.stderr)
            return 1
        print("decision pack is up to date")
        return 0
    for p, body in files.items():
        p.write_text(body)
    c = pack["counts"]
    print(f"decision pack: {c['questions']} questions, {c['needs_owner']} need the owner, {c['taken']} taken")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
