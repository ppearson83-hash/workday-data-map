#!/usr/bin/env python3
"""Guided interview for what the data cannot show (ASM-014).

    python3 assessment/interview/interview.py ask > answers.json          # ten questions on the terminal
    python3 assessment/engine.py assessment/packs/people.json extract.tsv 2026-12-01 [annotations.json|-] answers.json

The answers say which checks run and how findings rank. A weight only reorders findings; it never changes a metric
or a status. A skipped check is listed in the results with the answer that skipped it, so nothing disappears
silently. The answers, the question version and a digest are stored in the results, and the answers file is put
into the private snapshot with the extract (assessment/snapshots/store.py), so a rerun ranks the same way.
Stdlib only.
"""
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEVERITY = {"red": 3.0, "amber": 1.0}
MAX_WEIGHT = 3.0   # per pack and per check, so stacked answers cannot push one amber past every red
STATUS_ORDER = ["red", "amber", "green", "not_assessable"]


def load():
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))


def validate(answers, qs=None):
    """answers: {question id: option value}. Unknown questions or options are refused; missing ones have no effect."""
    qs = qs or load()
    by = {q["id"]: {o["value"] for o in q["options"]} for q in qs["questions"]}
    for k, v in (answers or {}).items():
        if k not in by:
            raise ValueError(f"unknown interview question {k!r}")
        if v not in by[k]:
            raise ValueError(f"{k}: {v!r} is not one of {sorted(by[k])}")
    return dict(sorted((answers or {}).items()))


def effects(answers, pack, qs=None, has_project_span=False):
    """Weights per pack or check id (multiplied across answers, capped at MAX_WEIGHT) and the checks each answer
    skips."""
    qs = qs or load()
    answers = validate(answers, qs)
    checks = {c["id"]: c["pack"] for c in pack["checks"]}
    packs = set(checks.values())
    weights, skipped, why = {}, {}, []
    for q in qs["questions"]:
        if q["id"] not in answers:
            continue
        o = next(o for o in q["options"] if o["value"] == answers[q["id"]])
        for k, w in ({} if o.get("only_without_project_span") and has_project_span else o.get("weights", {})).items():
            if k not in checks and k not in packs:
                raise ValueError(f"{q['id']}/{o['value']}: {k!r} is not a check or pack in {pack['pack']}")
            weights[k] = round(min(MAX_WEIGHT, weights.get(k, 1.0) * w), 4)
        for k in o.get("skip", []):
            if k not in checks and k not in packs:
                raise ValueError(f"{q['id']}/{o['value']}: cannot skip {k!r}, not a check or pack in {pack['pack']}")
            for c, p in checks.items():
                if c == k or p == k:
                    skipped.setdefault(c, f"{q['id']} answered '{o['label']}': {o['why']}")
        why.append({"question": q["id"], "answer": o["label"], "why": o["why"]})
    return {"weights": dict(sorted(weights.items())), "skipped": dict(sorted(skipped.items())), "why": why}


def apply(pack, answers, has_project_span=False):
    """The pack with skipped checks removed, and the interview record to store with the results."""
    if answers is None:
        return pack, None
    qs = load()
    ans = validate(answers, qs)
    eff = effects(ans, pack, qs, has_project_span)
    kept = dict(pack, checks=[c for c in pack["checks"] if c["id"] not in eff["skipped"]])
    record = {"version": qs["version"], "answers": ans, **eff, "pack_order": list(dict.fromkeys(c["pack"] for c in pack["checks"]))}
    # the digest covers what the answers did, not only what they were, so a change to the questions shows
    record["digest"] = hashlib.sha256(json.dumps({k: record[k] for k in ("version", "answers", "weights", "skipped")},
                                                 sort_keys=True).encode()).hexdigest()[:16]
    return kept, record


def weight(r, interview):
    w = (interview or {}).get("weights", {})
    return w.get(r["pack"], 1.0) * w.get(r["id"], 1.0)


def rank(results):
    """Red and amber findings, most important first: severity times the interview weight of its pack and check.
    Ties keep the default order (status, pack, id). Without an interview this is the default order."""
    iv = results.get("interview")
    rs = [r for r in results["results"] if r["status"] in SEVERITY]
    packs = (iv or {}).get("pack_order") or list(dict.fromkeys(r["pack"] for r in results["results"]))
    return sorted(rs, key=lambda r: (-SEVERITY[r["status"]] * weight(r, iv), STATUS_ORDER.index(r["status"]),
                                     packs.index(r["pack"]) if r["pack"] in packs else len(packs), r["id"]))


def ask(qs=None, inp=None, out=None):
    """Questions and prompts go to stderr, so `ask > answers.json` writes only the JSON."""
    qs, inp, out = qs or load(), inp or input, out or sys.stderr
    answers = {}
    for q in qs["questions"]:
        print(f"\n{q['id']}. {q['text']}", file=out)
        for i, o in enumerate(q["options"], 1):
            print(f"  {i}. {o['label']}", file=out)
        while True:
            print("Answer (number, or blank to skip): ", end="", file=out, flush=True)   # prompts never reach stdout
            a = inp("").strip()
            if not a:
                break
            if a.isdigit() and 1 <= int(a) <= len(q["options"]):
                answers[q["id"]] = q["options"][int(a) - 1]["value"]
                break
            print(f"Pick a number from 1 to {len(q['options'])}, or leave it blank.", file=out)
    return answers


if __name__ == "__main__":
    if sys.argv[1:] == ["ask"]:
        json.dump(ask(), sys.stdout, indent=1)
        print()
    else:
        sys.exit(__doc__)
