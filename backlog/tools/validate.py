#!/usr/bin/env python3
"""AI-023: validate every backlog wishlist and area file. Stdlib only.

  python3 backlog/tools/validate.py            exit 1 on an error, print warnings
  python3 backlog/tools/validate.py --json     the findings as JSON

Errors (exit 1):
  - a file that does not parse, or an item or wish missing a required field or carrying a bad value
  - an id used twice
  - a depends_on, reacts_to or exception follow-up naming a backlog item or wish that does not exist
  - more than 3 open P0 items in one area
  - a recorded exception (an unmet acceptance criterion on a closed item) with no follow-up item, or on an item
    that is not done
  - a wish that no item takes and that has no reason in backlog/ledger_reasons.json
Warnings: near-duplicate titles (a wish or item whose title matches another item's), with the item id; a gap in
an id sequence (AI-003 missing between AI-002 and AI-004). Gaps only warn: threads reserve ids before their row
lands, and PRs merge out of order.

Findings that were already in the files when this check arrived are listed, each with its reason, in
backlog/tools/validate_known.json; they are reported but do not fail. A new one does. The list only shrinks: a
test caps its length (test_known_list_only_shrinks), and an entry that no longer matches fails as stale. The lane
that fixes a listed finding (HR for HR-029, Security for SEC-049) removes its entry and lowers the cap in that PR.
"""
import difflib
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ITEM_FIELDS = {"id": str, "title": str, "type": str, "problem": str, "outcome": str, "personas": list,
               "source_wishes": list, "value": int, "effort": str, "priority": str, "acceptance_criteria": (list, str),
               "depends_on": list, "status": str}
WISH_FIELDS = {"id": str, "persona": str, "title": str, "story": str, "area": str, "value": int}
STATUSES = {"proposed", "picked", "in_progress", "done", "parked"}
PRIORITIES = {"P0", "P1", "P2", "P3"}
EFFORTS = {"S", "M", "L", "XL"}
ITEM_ID = re.compile(r"^([A-Z]{2,4})-(\d{3})$")
WISH_ID = re.compile(r"^([A-Z]{3,4})-(\d{2})$")
HEALTH_ID = re.compile(r"^HC-[A-Z]-\d{3}$")
MAX_OPEN_P0 = 3
NEAR = 0.92   # difflib ratio on normalised titles


def norm(t):
    return re.sub(r"[^a-z0-9 ]+", "", t.lower()).strip()


def load(root=ROOT):
    errors, areas, wishes = [], {}, []
    for p in sorted(glob.glob(os.path.join(root, "backlog/areas/*.json"))):
        try:
            areas[os.path.basename(p)[:-5]] = json.load(open(p, encoding="utf-8"))
        except ValueError as e:
            errors.append(f"{os.path.relpath(p, root)}: not valid JSON ({e})")
    for p in sorted(glob.glob(os.path.join(root, "backlog/wishlists/*.json"))):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except ValueError as e:
            errors.append(f"{os.path.relpath(p, root)}: not valid JSON ({e})"); continue
        if not isinstance(data, list):
            errors.append(f"{os.path.relpath(p, root)}: a wishlist is a JSON list of wishes"); continue
        persona = os.path.basename(p).split(".")[0]
        for w in data:
            if isinstance(w, dict):
                w = dict(w, _file=os.path.relpath(p, root), _persona=persona)
            wishes.append(w)
    return errors, areas, wishes


def refs(text, item_ids, wish_ids):
    """Backlog item and wish ids named in a free-text reacts_to. Ids of other catalogues (BP-04, SEC-01) are not ours."""
    item_pre = {ITEM_ID.match(i).group(1) for i in item_ids if ITEM_ID.match(i)}
    wish_pre = {WISH_ID.match(i).group(1) for i in wish_ids if WISH_ID.match(i)}
    out = []
    for tok in re.findall(r"\b[A-Z]{2,4}-\d{2,3}\b", text if isinstance(text, str) else " ".join(text or [])):
        m, n = ITEM_ID.match(tok), WISH_ID.match(tok)
        if (m and m.group(1) in item_pre) or (n and n.group(1) in wish_pre):
            out.append(tok)
    return out


def gaps(ids, pattern):
    by = {}
    for i in ids:
        m = pattern.match(i)
        if m:
            by.setdefault(m.group(1), set()).add(int(m.group(2)))
    width = 3 if pattern is ITEM_ID else 2
    return sorted(f"{p}-{n:0{width}d}" for p, nums in by.items() for n in range(1, max(nums)) if n not in nums)


def check(root=ROOT):
    errors, areas, wishes = load(root)
    warnings = []
    items = []
    for key, a in areas.items():
        if not isinstance(a, dict) or not isinstance(a.get("items"), list) or a.get("area") != key:
            errors.append(f"backlog/areas/{key}.json: needs \"area\": \"{key}\" and an \"items\" list"); continue
        for it in a["items"]:
            if isinstance(it, dict):
                items.append((key, it))
            else:
                errors.append(f"backlog/areas/{key}.json: an item is not an object")

    # schema
    for key, it in items:
        where = f"{key}/{it.get('id', '?')}"
        for f, t in ITEM_FIELDS.items():
            if f not in it:
                errors.append(f"{where}: missing {f}")
            elif not isinstance(it[f], t) or (t is int and isinstance(it[f], bool)):
                errors.append(f"{where}: {f} has the wrong type")
        if isinstance(it.get("id"), str) and not ITEM_ID.match(it["id"]):
            errors.append(f"{where}: id is not PREFIX-NNN")
        if it.get("status") not in STATUSES:
            errors.append(f"{where}: status {it.get('status')!r} is not one of {sorted(STATUSES)}")
        if it.get("priority") not in PRIORITIES:
            errors.append(f"{where}: priority {it.get('priority')!r}")
        if it.get("effort") not in EFFORTS:
            errors.append(f"{where}: effort {it.get('effort')!r}")
        if not it.get("acceptance_criteria"):
            errors.append(f"{where}: no acceptance criteria")
    for w in wishes:
        if not isinstance(w, dict):
            errors.append("a wish is not an object"); continue
        for f, t in WISH_FIELDS.items():
            if not isinstance(w.get(f), t):
                errors.append(f"{w['_file']}/{w.get('id', '?')}: {f} missing or the wrong type")
        if isinstance(w.get("id"), str) and not WISH_ID.match(w["id"]):
            errors.append(f"{w['_file']}/{w.get('id')}: id is not PERSONA-NN")
    wishes = [w for w in wishes if isinstance(w, dict) and isinstance(w.get("id"), str)]

    # ids: duplicates and gaps
    seen = {}
    for key, it in items:
        i = it.get("id")
        if i in seen:
            errors.append(f"duplicate item id {i} ({seen[i]} and {key})")
        seen.setdefault(i, key)
    wseen = {}
    for w in wishes:
        if w.get("id") in wseen:
            errors.append(f"duplicate wish id {w['id']} ({wseen[w['id']]} and {w['_file']})")
        wseen.setdefault(w.get("id"), w["_file"])
    item_ids, wish_ids = set(seen), set(wseen)
    warnings += [f"skipped item id {g}" for g in gaps({i for i in item_ids if isinstance(i, str)}, ITEM_ID)]
    warnings += [f"skipped wish id {g}" for g in gaps(wish_ids, WISH_ID)]

    # references
    by_id = {it["id"]: it for _, it in items if isinstance(it.get("id"), str)}
    for key, it in items:
        for d in it.get("depends_on") or []:
            if d not in item_ids:
                errors.append(f"{it.get('id')}: depends_on names {d}, which is not a backlog item")
        for s in it.get("source_wishes") or []:
            if HEALTH_ID.match(s):
                continue   # tenant health items (TH-) are sourced from health check ids, not persona wishes
            if s not in wish_ids:
                errors.append(f"{it.get('id')}: source_wishes names {s}, which is not a wish")
        exc = it.get("exceptions") or []
        if not isinstance(exc, list):
            errors.append(f"{it.get('id')}: exceptions is a list of {{criterion, follow_up}}"); exc = []
        if exc and it.get("status") != "done":
            errors.append(f"{it.get('id')}: records exceptions but is not done (exceptions are unmet criteria on a closed item)")
        for x in exc:
            fu = x.get("follow_up") if isinstance(x, dict) else None
            if not isinstance(x, dict) or not str(x.get("criterion", "")).strip():
                errors.append(f"{it.get('id')}: an exception needs the unmet criterion quoted in \"criterion\"")
            if not fu:
                errors.append(f"{it.get('id')}: exception without a follow-up item id")
            elif fu not in item_ids:
                errors.append(f"{it.get('id')}: exception follow-up {fu} is not a backlog item")
    for w in wishes:
        for r in refs(w.get("reacts_to") or "", item_ids, wish_ids):
            if r not in item_ids and r not in wish_ids:
                errors.append(f"{w['id']}: reacts_to names {r}, which does not exist")

    # open P0 per area
    for key, a in areas.items():
        if not isinstance(a, dict) or not isinstance(a.get("items"), list):
            continue
        n = sum(1 for it in a["items"] if isinstance(it, dict) and it.get("priority") == "P0" and it.get("status") not in ("done", "parked"))
        if n > MAX_OPEN_P0:
            errors.append(f"area {key} has {n} open P0 items (at most {MAX_OPEN_P0})")

    # every wish is taken or has a reason
    reasons = ledger_reasons(root)
    taken = {s for _, it in items for s in it.get("source_wishes") or []}
    for w in wishes:
        if w["id"] not in taken and not reasons.get(w["id"]):
            errors.append(f"{w['id']}: no item takes this wish and backlog/ledger_reasons.json gives no reason")

    # near-duplicate titles
    titles = [(it["id"], norm(it.get("title", ""))) for _, it in items if isinstance(it.get("id"), str)]
    exact = {}
    for i, t in titles:
        exact.setdefault(t, []).append(i)
    for t, ids in exact.items():
        if len(ids) > 1:
            warnings.append(f"near-duplicate items: {', '.join(ids)} share the title")
    for w in wishes:
        wt = norm(w.get("title", ""))
        sm = difflib.SequenceMatcher(None, autojunk=False)
        sm.set_seq2(wt)   # cached side; the cheap upper bounds skip most pairs
        for i, t in titles:
            sm.set_seq1(t)
            if wt == t or (sm.real_quick_ratio() >= NEAR and sm.quick_ratio() >= NEAR and sm.ratio() >= NEAR):
                if w["id"] not in (by_id[i].get("source_wishes") or []):
                    warnings.append(f"near-duplicate wish: {w['id']} has the same title as item {i}")
                break

    known = json.load(open(os.path.join(root, "backlog/tools/validate_known.json"), encoding="utf-8"))["known"]
    known_msgs = {k["finding"] for k in known}
    new = [e for e in errors if e not in known_msgs]
    grandfathered = [e for e in errors if e in known_msgs]
    stale = sorted(known_msgs - set(errors))
    return {"errors": new, "known": grandfathered, "stale_known": stale, "warnings": warnings,
            "counts": {"items": len(items), "wishes": len(wishes)}}


def ledger_reasons(root=ROOT):
    p = os.path.join(root, "backlog/ledger_reasons.json")
    return json.load(open(p, encoding="utf-8")).get("not_taken", {}) if os.path.exists(p) else {}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = check()
    if "--json" in argv:
        print(json.dumps(r, indent=1))
    else:
        for e in r["errors"]:
            print(f"ERROR {e}")
        for e in r["stale_known"]:
            print(f"ERROR fixed, remove from backlog/tools/validate_known.json: {e}")
        for e in r["known"]:
            print(f"known {e}")
        for w in r["warnings"]:
            print(f"warning {w}")
        print(f"{r['counts']['items']} items, {r['counts']['wishes']} wishes: {len(r['errors'])} errors, "
              f"{len(r['known'])} known, {len(r['warnings'])} warnings")
    return 1 if r["errors"] or r["stale_known"] else 0


if __name__ == "__main__":
    sys.exit(main())
