#!/usr/bin/env python3
"""Merge backlog/areas/*.json into backlog.json and BACKLOG.md (repo root). Stdlib only.
Area files are the source of truth for items; edit those (or let a PM agent), then rerun."""
import json, glob, os, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDER = ["data-map", "ai-platform", "security", "hr", "psa", "finance", "assessment", "tenant-health", "integration", "agents-activity", "tenant-build", "usage", "fabric", "connections", "operating-model", "industry"]
NAMES = {"data-map": "Data map and explorer", "ai-platform": "AI/agent platform and MCP", "security": "Security and trust",
         "hr": "HR system", "psa": "PSA system", "finance": "Finance system", "assessment": "Setup and operating model assessment", "tenant-health": "Tenant health", "integration": "Integration build engine", "agents-activity": "Agents and activity", "tenant-build": "Tenant build", "usage": "Module usage and API forecast", "fabric": "Fabric and analytics", "connections": "Tenant connections", "operating-model": "Operating model", "industry": "Industry solutions"}
EFF = {"S": 1, "M": 2, "L": 3, "XL": 4}
areas = {}
for p in glob.glob(os.path.join(ROOT, "backlog/areas/*.json")):
    a = json.load(open(p)); areas[a["area"]] = a
wishes = []
for p in sorted(glob.glob(os.path.join(ROOT, "backlog/wishlists/*.json"))):
    wishes += json.load(open(p))
wish_ids = {w["id"] for w in wishes}
items, used = [], set()
for k in ORDER:
    for it in areas.get(k, {}).get("items", []):
        it["area"] = k; items.append(it); used.update(it.get("source_wishes", []))
rec = set(meta_rec := json.load(open(os.path.join(ROOT, "backlog/iteration.json"))).get("recommended", []))
for i in items: i["recommended"] = i["id"] in rec
key = lambda i: (i["priority"], -int(i["value"]), EFF.get(i["effort"], 9), i["id"])
items.sort(key=key)
iteration_path = os.path.join(ROOT, "backlog/iteration.json")
meta = json.load(open(iteration_path)) if os.path.exists(iteration_path) else {"iteration": 1}
# BACKLOG_DATE pins the date, so CI can rebuild with the committed date and compare (backlog-light.yml, AI-031)
out = {"generated": os.environ.get("BACKLOG_DATE") or datetime.date.today().isoformat(), "iteration": meta["iteration"],
       "areas": [{"key": k, "name": NAMES[k], "vision": areas[k].get("vision", ""),
                  "open_questions_for_owner": areas[k].get("open_questions_for_owner", [])} for k in ORDER if k in areas],
       "counts": {"wishes": len(wishes), "items": len(items),
                  "wishes_not_in_any_item": sorted(wish_ids - used), "unknown_wish_refs": sorted(used - wish_ids)},
       "items": items}
json.dump(out, open(os.path.join(ROOT, "backlog.json"), "w"), indent=1, ensure_ascii=False)

L = ["# Backlog", "",
     f"Iteration {meta['iteration']}, generated {out['generated']} by `backlog/build_backlog.py`. Do not edit by hand: "
     "edit `backlog/areas/<area>.json` and rerun. How the loop works: [backlog/OPERATING_MODEL.md](backlog/OPERATING_MODEL.md).", "",
     f"{len(items)} items from {len(wishes)} persona wishes (8 personas, {len(out['areas'])} product areas, {meta['iteration']} iterations). "
     "Status values: proposed, picked, in_progress, done, parked.", "",
     "## Suggested first picks", "", "The orchestrator's pick across all areas: " + ", ".join(meta_rec) + ".", "",
     "## Do next (P0)", "", "| Id | Item | Area | Value | Effort | Personas | Status |", "|---|---|---|---|---|---|---|"]
for i in items:
    if i["priority"] == "P0":
        L.append(f"| {i['id']} | {i['title']} | {NAMES[i['area']]} | {i['value']} | {i['effort']} | {', '.join(i.get('personas', []))} | {i.get('status','proposed')} |")
L += ["", "## Decisions needed from the owner", ""]
for a in out["areas"]:
    for q in a["open_questions_for_owner"]:
        L.append(f"- **{a['name']}**: {q}")
for k in ORDER:
    if k not in areas: continue
    L += ["", f"## {NAMES[k]}", "", areas[k].get("vision", ""), ""]
    for i in [x for x in items if x["area"] == k]:
        L += [f"### {i['id']} {i['title']}", "",
              f"{i['priority']} · value {i['value']} · effort {i['effort']} · {i['type']} · status {i.get('status','proposed')}", "",
              f"**Problem.** {i['problem']}", "", f"**Outcome.** {i['outcome']}", "", "**Acceptance criteria**", ""]
        L += [f"- [ ] {c}" for c in i["acceptance_criteria"]]
        L += ["", f"Personas: {', '.join(i.get('personas', []))}. From wishes: {', '.join(i.get('source_wishes', []))}. "
              f"Depends on: {', '.join(i.get('depends_on', [])) or 'nothing'}. Evidence: {i.get('evidence','')}", ""]
open(os.path.join(ROOT, "BACKLOG.md"), "w").write("\n".join(L) + "\n")
print(json.dumps(out["counts"], indent=1)); print({p: sum(1 for i in items if i["priority"] == p) for p in ["P0","P1","P2","P3"]})

# Modules: delivery streams that each own folders (backlog/modules.json). Explicit item ids win over areas.
mods = json.load(open(os.path.join(ROOT, "backlog/modules.json")))
explicit = {i: m["key"] for m in mods for i in m.get("items", [])}
by_area = {a: m["key"] for m in mods for a in m.get("areas", [])}
by_id = {i["id"]: i for i in items}
SR = {"in_progress": 0, "picked": 1, "proposed": 2, "done": 9}
PR_ = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
for i in items:
    i["module"] = explicit.get(i["id"]) or by_area[i["area"]]
    i["ready"] = all(by_id[d].get("status") == "done" for d in i.get("depends_on", []) if d in by_id)
# A loop in depends_on means no item inside it can ever be ready, so fail the build.
def _loop():
    open_ = {i["id"]: [d for d in i.get("depends_on", []) if d in by_id and by_id[d].get("status") != "done"] for i in items if i.get("status") != "done"}
    state = {}
    def walk(v, path):
        state[v] = 1
        for w in open_.get(v, []):
            if state.get(w) == 1:
                return path[path.index(w):] + [w] if w in path else [v, w]
            if w not in state:
                r = walk(w, path + [w])
                if r: return r
        state[v] = 2
    for v in open_:
        if v not in state:
            r = walk(v, [v])
            if r: return r
_l = _loop()
if _l:
    raise SystemExit("Dependency loop in the backlog: " + " -> ".join(_l))
mod_out, md = [], ["# Modules", "", "Generated by `backlog/build_backlog.py` from `backlog/modules.json`. Each module owns its folders; a change to another module's folder goes through a pull request that module reviews.", ""]
for m in mods:
    mine = [i for i in items if i["module"] == m["key"]]
    q = sorted([i for i in mine if i.get("status", "proposed") != "done"], key=lambda i: (SR.get(i.get("status", "proposed"), 2), PR_[i["priority"]], not i["ready"], -i.get("value", 0), i["id"]))
    mod_out.append({"key": m["key"], "name": m["name"], "owns": m["owns"], "note": m.get("note", ""), "link": m.get("link", ""), "link_label": m.get("link_label", ""), "total": len(mine),
                    "done": sum(1 for i in mine if i.get("status") == "done"), "active": sum(1 for i in mine if i.get("status") in ("in_progress", "picked")),
                    "queue": [{"id": i["id"], "title": i["title"], "priority": i["priority"], "status": i.get("status", "proposed"), "ready": i["ready"]} for i in q[:6]]})
    md += [f"## {m['name']}", "", "Owns: " + ", ".join(f"`{o}`" for o in m["owns"]) + ".", ""] + ([m["note"], ""] if m.get("note") else [])
    md += ["| # | Item | Priority | Status | Ready |", "|---|---|---|---|---|"] + [f"| {n} | {i['id']} {i['title']} | {i['priority']} | {i.get('status','proposed')} | {'yes' if i['ready'] else 'waits on ' + ', '.join(d for d in i['depends_on'] if by_id[d].get('status') != 'done')} |" for n, i in enumerate(q, 1)] + [""]
open(os.path.join(ROOT, "backlog/MODULES.md"), "w").write("\n".join(md))

# Data for the "Project status" artifact (backlog/status/index.html fetches status.json)
ws = json.load(open(os.path.join(ROOT, "backlog/workstreams.json")))
waiting = json.load(open(os.path.join(ROOT, "backlog/waiting.json")))
# AI-029: rebuild the owner decision pack, then show the decisions kept for the owner under "Waiting on you".
import subprocess, sys
_pack = subprocess.run([sys.executable, os.path.join(ROOT, "backlog/tools/decision_pack.py")], capture_output=True, text=True)
if _pack.returncode:
    raise SystemExit("decision pack failed:\n" + _pack.stdout + _pack.stderr)
for _d in json.load(open(os.path.join(ROOT, "backlog/decisions/pack.json")))["decisions"]:
    if _d["status"] != "owner" or "demo tenant" in _d["short"]:
        continue  # the tenant extension is already in waiting.json with its sign-in step
    waiting.append({"title": "Decide: " + _d["short"],
                    "note": f"Holds up {_d['blocks_count']} item{'' if _d['blocks_count'] == 1 else 's'}. If you say nothing by {_d['take_by']} we go with: {_d['default']}"})
open_prs = json.load(open(os.path.join(ROOT, "backlog/open_prs.json")))
done = sum(1 for i in items if i.get("status") == "done")
status = {"updated": out["generated"], "iteration": out["iteration"],
          "summary": f"{len(items)} backlog items across {len(out['areas'])} product areas, drawn from {len(wishes)} wishes by 8 personas. {done} done so far.",
          "workstreams": ws, "waiting": waiting, "open_prs": open_prs, "modules": mod_out, "areas": out["areas"],
          "items": [{k: i.get(k) for k in ("id","title","area","type","problem","outcome","personas","value","effort","priority","acceptance_criteria","depends_on","recommended","module")} | {"status": i.get("status", "proposed")} for i in items]}
json.dump(status, open(os.path.join(ROOT, "backlog/status/status.json"), "w"), ensure_ascii=False)
