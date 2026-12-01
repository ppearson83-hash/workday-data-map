#!/usr/bin/env python3
"""Merge backlog/areas/*.json into backlog.json and BACKLOG.md (repo root). Stdlib only.
Area files are the source of truth for items; edit those (or let a PM agent), then rerun."""
import json, glob, os, datetime
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDER = ["data-map", "ai-platform", "security", "hr", "psa", "finance", "assessment", "tenant-health", "integration"]
NAMES = {"data-map": "Data map and explorer", "ai-platform": "AI/agent platform and MCP", "security": "Security and trust",
         "hr": "HR system", "psa": "PSA system", "finance": "Finance system", "assessment": "Setup and operating model assessment", "tenant-health": "Tenant health", "integration": "Integration build engine"}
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
out = {"generated": datetime.date.today().isoformat(), "iteration": meta["iteration"],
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

# Data for the "Project status" artifact (backlog/status/index.html fetches status.json)
ws = json.load(open(os.path.join(ROOT, "backlog/workstreams.json")))
waiting = json.load(open(os.path.join(ROOT, "backlog/waiting.json")))
open_prs = json.load(open(os.path.join(ROOT, "backlog/open_prs.json")))
done = sum(1 for i in items if i.get("status") == "done")
status = {"updated": out["generated"], "iteration": out["iteration"],
          "summary": f"{len(items)} backlog items across {len(out['areas'])} product areas, drawn from {len(wishes)} wishes by 8 personas. {done} done so far.",
          "workstreams": ws, "waiting": waiting, "open_prs": open_prs, "areas": out["areas"],
          "items": [{k: i.get(k) for k in ("id","title","area","type","problem","outcome","personas","value","effort","priority","acceptance_criteria","depends_on","recommended")} | {"status": i.get("status", "proposed")} for i in items]}
json.dump(status, open(os.path.join(ROOT, "backlog/status/status.json"), "w"), ensure_ascii=False)
