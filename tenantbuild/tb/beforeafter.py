"""Before and after a package (TB-010). Stdlib only.

An apply reads every record of each object the package loads before its first write and again after its last
(runner.run calls capture() twice), and diff() compares the two: a count per object before and after, and the keys
added, changed (with the fields that changed) and removed, each marked as in the package's own file or not. A key
that changed but is not in the file was changed by someone else during the run, so the comparison is not only this
package. Every kind of difference says why it matters and what to do.

The health score is added offline, from the private store, because the run in Actions has no capture store:

    python3 -m tb.beforeafter score <run dir> --after <capture store> [--before <capture store>] [--as-of D]
    python3 -m tb.beforeafter page <run dir> > before_after.html      # the run as one page of charts
    python3 -m tb.beforeafter page --sample > beforeafter_sample.html  # the made-up run kept in the repo

`score` runs the TH-003 offline score (health/snapshot.py build) on a TH-018 capture of the tenant taken after the
package, and on one taken before when given, and records both in before_after.json with every check whose status got
worse. A run directory holds tenant records, so before_after.json and the page stay in the private store (SEC-003).
"""
from __future__ import annotations

import argparse, datetime, hashlib, html, importlib, json, os, sys

from . import template as T

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(HERE)
KINDS = {
    "added": ("Records the package created",
              "Every record the package adds is configuration the tenant now depends on: reports, security and business "
              "processes can start using it at once.",
              "Check the list matches the package's file; rescind anything unexpected in Workday before people use it."),
    "changed": ("Records the package updated",
                "An update rewrites a live record, so everything that uses it (reports, routing, security) changes with it.",
                "Check each changed field against the plan; the run's read-back already verified the fields it owns."),
    "outside": ("Changed during the run, but not by this package",
                "Someone or something else changed these records while the package ran, so the before and after are not "
                "only this package's doing.",
                "Find who changed them in Workday's audit trail before relying on this comparison."),
    "knock_on": ("Changed as a knock-on of this package's writes",
                 "Only a figure that follows from other records changed, such as the number of job profiles in a family "
                 "after the package added profiles to it, so the record itself was not rewritten.",
                 "Nothing to undo; check the count matches the records the package wrote."),
    "removed": ("Records gone after the run",
                "Tenant Build never deletes, so a record that is gone means a change outside the run or a read that came "
                "back short.",
                "Read the object again; if the record is still missing, check the audit trail and restore it."),
}
WORSE = {"green": 0, "amber": 1, "red": 2}


def runner_now():
    from .runner import now
    return now()


def fault_of(body):
    from .client import fault
    return fault(body)


def steps_of(req, pkg):
    """The ready api steps the request selects, as the runner runs them."""
    return [s for s in pkg["steps"] if (not req.get("steps") or s["id"] in req["steps"])
            and s["method"] == "api" and s["status"] == "ready"]


class ReadBudget(Exception):
    """The comparison's reads would pass the request's max_reads: the comparison is skipped, the apply goes on."""


def _rsha(rec):
    return hashlib.sha256(json.dumps(rec, sort_keys=True, default=sorted).encode()).hexdigest()


def capture(client, req, pkg, state):
    """Every record of each object the selected steps load, read once per object: {object: {key: fields}}.

    Each page read counts against the request's max_reads (default 200), shared by the before and the after reads;
    when the next page would pass it the capture stops with ReadBudget. Fields the run does not own (_unowned) are
    kept: a change to them is a change too."""
    limit = int(req.get("max_reads", 200))
    out = {}
    for step in steps_of(req, pkg):
        tmpl = T.load(step["template"])
        if tmpl["object"] in out:
            continue
        adapter, svc, recs, page, pages = importlib.import_module(f".objects.{tmpl['object']}", __package__), step["operation"].split(".")[0], {}, 1, 1
        while page <= pages:
            if state.get("reads", 0) >= limit:
                raise ReadBudget(f"the comparison needs more than max_reads ({limit}) page reads; raise max_reads "
                                 "or set before_after false")
            state["reads"] = state.get("reads", 0) + 1
            status, body = client.soap(svc, adapter.read_body(ids=None, page=page))
            if status != 200:
                raise RuntimeError(f"read failed: {fault_of(body)}")
            r, pages, _ = adapter.parse(body)
            recs.update(r)
            page += 1
        out[tmpl["object"]] = recs
        state.setdefault("derived", {})[tmpl["object"]] = sorted(getattr(adapter, "DERIVED_UNOWNED", ()))
    return out


def sent_keys(out_dir, pkg):
    """The keys this run wrote, by object, from the run's ledger: every write it sent that Workday did not refuse. The
    ledger line is written before the write goes out, so a step that stops part-way still counts what it wrote. Rows
    rejected, blocked, not sent or refused are not the package's doing, whatever the file says."""
    obj = {s["operation"]: T.load(s["template"])["object"] for s in pkg["steps"] if s.get("template") and s.get("operation")}
    keys, path = set(), os.path.join(out_dir, "ledger.jsonl")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            rec = json.loads(line)
            if rec.get("operation") in obj and rec.get("event") in ("sending", "failed"):
                # a 'sending' line with no 'failed' after it may have landed (a crash or timeout part-way): ours
                k = (obj[rec["operation"]], rec["key"])
                if rec["event"] == "sending":
                    keys.add(k)
                elif rec.get("outcome") != "error":   # Workday answered no; a timeout ("error") may still have written
                    keys.discard(k)
    out = {}
    for o, k in sorted(keys):
        out.setdefault(o, set()).add(k)
    return out


def _changed_fields(b, a):
    """Fields that differ; inside _unowned, the names of the unowned children that differ, as '_unowned.<name>'."""
    out = []
    for f in sorted(set(a) | set(b)):
        if a.get(f) == b.get(f):
            continue
        if f == "_unowned" and isinstance(a.get(f) or {}, dict) and isinstance(b.get(f) or {}, dict):
            ua, ub = a.get(f) or {}, b.get(f) or {}
            out += [f"_unowned.{k}" for k in sorted(set(ua) | set(ub)) if ua.get(k) != ub.get(k)]
        else:
            out.append(f)
    return out


def diff(before, after, owned, derived=None):
    """{object: {before, after, added, changed, knock_on, outside, removed, unchanged}}; keys sorted, changes by field.

    derived names, per object, the unowned fields that follow from other records (DERIVED_UNOWNED on the adapter): a
    record the run did not write whose only change is in those is a knock-on of the run's writes when it wrote
    anything, not someone else's change."""
    derived, wrote = derived or {}, any(owned.values())
    out = {}
    for obj in sorted(set(before) | set(after)):
        b, a, mine = before.get(obj, {}), after.get(obj, {}), owned.get(obj, set())
        knock = {f"_unowned.{k}" for k in derived.get(obj, ())}
        added = sorted(k for k in a if k not in b)
        changed = {k: _changed_fields(b[k], a[k]) for k in sorted(set(a) & set(b)) if a[k] != b[k]}
        follows = {k for k, f in changed.items() if k not in mine and wrote and f and set(f) <= knock}
        out[obj] = {
            "before": len(b), "after": len(a),
            "added": [k for k in added if k in mine],
            "changed": [{"key": k, "fields": f} for k, f in changed.items() if k in mine],
            "knock_on": [{"key": k, "fields": changed[k]} for k in sorted(follows)],
            "outside": sorted([k for k in added if k not in mine] + [k for k in changed if k not in mine and k not in follows]),
            "removed": sorted(k for k in b if k not in a),
            "unchanged": sum(1 for k in set(a) & set(b) if a[k] == b[k]),
        }
    return out


def summary(d):
    """What before_after.json carries: counts per object and the key lists, plus each kind's why and what to do."""
    return {"objects": d, "kinds": {k: {"title": t, "why_it_matters": w, "next_step": n} for k, (t, w, n) in KINDS.items()},
            "clean": not any(o["outside"] or o["removed"] for o in d.values())}


def record(out_dir, client, req, pkg, phase, state, report=None):
    """Called by the runner on an apply, before ('before') and after ('after') the steps. Never raises: a failure is
    recorded in state['error'] and the run goes on, because the comparison must never change what is written.

    On disk, capture_<phase>.json holds one hash per record (not the records), and before_after.json holds the
    before and after fields of the records that differ only. request before_after: false switches it off."""
    if req.get("before_after") is False:
        state["error"] = "switched off (before_after false)"
        return None
    try:
        snap = capture(client, req, pkg, state)
        state[f"{phase}_read_at"] = runner_now()
        json.dump({"read_at": state[f"{phase}_read_at"], "objects": {o: {k: _rsha(r) for k, r in recs.items()}
                                                                       for o, recs in snap.items()}},
                  open(os.path.join(out_dir, f"capture_{phase}.json"), "w", encoding="utf-8"), indent=1, sort_keys=True)
        state[phase] = snap
        if phase == "after" and "before" in state:
            d = diff(state["before"], snap, sent_keys(out_dir, pkg), state.get("derived"))
            doc = summary(d)
            doc["run"] = {"before_read_at": state["before_read_at"], "after_read_at": state["after_read_at"],
                          "page_reads": state.get("reads", 0)}
            doc["records"] = {o: {k: {"before": state["before"].get(o, {}).get(k), "after": snap.get(o, {}).get(k)}
                                  for k in [x if isinstance(x, str) else x["key"] for kind in ("added", "changed", "knock_on", "outside", "removed")
                                            for x in v[kind]]} for o, v in d.items()}
            json.dump(doc, open(os.path.join(out_dir, "before_after.json"), "w", encoding="utf-8"), indent=1, sort_keys=True,
                      default=sorted)
            return doc
    except Exception as e:   # the public log gets nothing: the report is sealed with the run
        state["error"] = f"{phase}: {type(e).__name__}: {e}"[:500]
    return None


# ---------------------------------------------------------------------------------------------------------------
# The health score, offline.

def _health():
    sys.path.insert(0, os.path.join(ROOT, "health"))
    import snapshot   # health/snapshot.py: imports health/capture.py, which reads backlog/health
    return snapshot


def health(store, as_of):
    doc = _health().build(store, as_of, run_id="tenant-build")
    sc = doc["score"]
    times = sorted(src["captured_at"] for r in doc["snapshot"]["results"].values() for src in r.get("sources", [])
                   if src.get("captured_at"))
    return {"score": sc["score"], "band": sc["band"], "coverage": sc["coverage"], "cap": sc["cap"],
            "captured_from": times[0] if times else None, "captured_to": times[-1] if times else None,
            "statuses": {cid: r["status"] for cid, r in doc["snapshot"]["results"].items()}}


def _t(x):
    """An ISO time as UTC; a date alone is its midnight UTC, a time with no offset is taken as UTC."""
    if not x:
        return None
    d = datetime.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).astimezone(datetime.timezone.utc)


def timing(run, after=None, before=None):
    """Problems with when the stores were captured against the run's reads: an after store captured (even partly)
    before the run's last read does not show the package; a before store captured after its first read may."""
    out = []
    if after and run.get("after_read_at") and (after.get("captured_from") is None
                                               or _t(after["captured_from"]) < _t(run["after_read_at"])):
        out.append({"store": "after", "problem": "captured before the run finished",
                    "why_it_matters": "A capture from before the package's writes scores the tenant without them, so the "
                                      "score after is not the package's result.",
                    "next_step": "Take a new TH-018 capture now and score again with it as --after."})
    if before and run.get("before_read_at") and (before.get("captured_to") is None
                                                 or _t(before["captured_to"]) > _t(run["before_read_at"])):
        out.append({"store": "before", "problem": "captured after the run started",
                    "why_it_matters": "A before capture that includes some of the package's writes hides part of its "
                                      "effect, so the difference looks smaller than it is.",
                    "next_step": "Use a capture taken before the run as --before, or compare against the after score only."})
    return out


def worse(before, after):
    """Checks whose status got worse between two scored captures, with the catalogue's why and what to do."""
    cat = {c["id"]: c for c in _health().catalogue_doc()["checks"]}
    out = []
    for cid, s in sorted(after["statuses"].items()):
        was = before["statuses"].get(cid)
        if s in WORSE and was in WORSE and WORSE[s] > WORSE[was]:
            c = cat.get(cid, {})
            out.append({"check": cid, "title": c.get("title"), "from": was, "to": s,
                        "why_it_matters": c.get("why_it_matters"), "next_step": c.get("next_step")})
    return out


def score(run_dir, after_store, before_store=None, as_of=None):
    as_of = as_of or datetime.date.today().isoformat()
    path = os.path.join(run_dir, "before_after.json")
    doc = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
    a = health(after_store, as_of)
    keep = lambda h: {k: v for k, v in h.items() if k != "statuses"}
    doc["health"] = {"as_of": as_of, "after": keep(a)}
    b = None
    if before_store:
        b = health(before_store, as_of)
        doc["health"]["before"] = keep(b)
        doc["health"]["worse"] = worse(b, a)
    doc["health"]["timing"] = timing(doc.get("run") or {}, a, b)
    json.dump(doc, open(path, "w", encoding="utf-8"), indent=1, sort_keys=True)
    return doc


# ---------------------------------------------------------------------------------------------------------------
# The page.

def page(doc, sample=False):
    # The page reuses the site's chrome and the scenarios page helpers; this module is run as a CLI, so adding the
    # repository root and assessment/scenarios to the path here is local to that one process.
    sys.path[:0] = [ROOT, os.path.join(ROOT, "assessment", "scenarios")]
    from design.chrome import SITE, site_footer, site_header
    from page import CSS, UI_JS, chart, plural, section, stacked, stat, table
    e = html.escape
    objs = doc.get("objects", {})
    kinds = doc.get("kinds") or {k: {"title": t, "why_it_matters": w, "next_step": n} for k, (t, w, n) in KINDS.items()}
    added = sum(len(o["added"]) for o in objs.values())
    changed = sum(len(o["changed"]) for o in objs.values())
    odd = sum(len(o["outside"]) + len(o["removed"]) for o in objs.values())
    stats = [stat("Objects", str(len(objs)), "read before and after"),
             stat("Added and updated", f"{added} and {changed}", "by this package"),
             stat("Outside the package", str(odd), "changed by others, or gone")]
    h = doc.get("health") or {}
    if h.get("after"):
        stats.append(stat("Health after", str(h["after"]["score"]) if h["after"]["score"] is not None else "Not scored",
                          h["after"].get("band") or "", ))
    rows = [(o.capitalize().replace("_", " "), [("Unchanged", v["unchanged"] + len(v.get("knock_on", [])), "s1"), ("Updated", len(v["changed"]), "info"),
                                                ("Added", len(v["added"]), "good"),
                                                ("Outside the package", len(v["outside"]), "warning")]) for o, v in objs.items()]
    take = (f"The package added {plural(added, 'record')} and updated {plural(changed, 'record')}"
            + (f"; {plural(odd, 'record')} changed outside it or went missing, so check those first." if odd else
               ", and nothing else in these objects changed during the run."))
    flat = [{"object": o, "before": v["before"], "after": v["after"], "added": len(v["added"]), "changed": len(v["changed"]),
             "knock_on": len(v.get("knock_on", [])), "outside": len(v["outside"]), "removed": len(v["removed"])} for o, v in objs.items()]
    charts = [chart("What the package changed", "Records per object after the run, by what happened to them (removed "
                    "records are in the table, not the bars)", take,
                    kinds["added"]["why_it_matters"], kinds["added"]["next_step"], stacked(rows),
                    table([("object", "Object", False), ("before", "Before", True), ("after", "After", True),
                           ("added", "Added", True), ("changed", "Updated", True), ("knock_on", "Knock-on", True),
                           ("outside", "Outside", True),
                           ("removed", "Removed", True)], flat, "Before and after per object"),
                    keys=[("Unchanged (knock-on counts included)", "s1"), ("Updated", "info"), ("Added", "good"), ("Outside the package", "warning")])]
    lists = []
    for kind in ("outside", "removed", "changed", "knock_on", "added"):
        items = [(o, x if isinstance(x, str) else f"{x['key']} ({', '.join(x['fields'])})") for o, v in objs.items()
                 for x in v.get(kind, [])]
        if items:
            k = kinds[kind]
            lists.append(f'<div class="ds-card"><h3>{e(k["title"])} ({len(items)})</h3><p>{e(k["why_it_matters"])}</p>'
                         f'<p><strong>What to do:</strong> {e(k["next_step"])}</p><ul>'
                         + "".join(f"<li>{e(o)}: {e(s)}</li>" for o, s in items[:50]) + "</ul></div>")
    for t in h.get("timing") or []:
        lists.insert(0, f'<div class="ds-card"><h3>The {e(t["store"])} capture was {e(t["problem"])}</h3>'
                        f'<p>{e(t["why_it_matters"])}</p><p><strong>What to do:</strong> {e(t["next_step"])}</p></div>')
    if h.get("worse"):
        lists.insert(0, '<div class="ds-card"><h3>Health checks that got worse</h3><ul>' + "".join(
            f"<li><strong>{e(w['check'])} {e(w['title'] or '')}</strong>: {e(w['from'])} to {e(w['to'])}. "
            f"{e(w['why_it_matters'] or '')} <em>{e(w['next_step'] or '')}</em></li>" for w in h["worse"]) + "</ul></div>")
    note = ("Made-up sample run: invented objects and keys." if sample else
            "Built from a tenant's own run: it holds tenant records, so keep it in the private store.")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Before and after</title><style>{CSS}</style></head><body class="ds">'
            f'{site_header("build", "Before and after", base=SITE)}<main class="ds-page">'
            '<header class="ds-section"><h1>What did this package change?</h1>'
            f'<p class="ds-chart__sub">{e(note)} Every object the package loads is read before the first write and after '
            'the last; the health score comes from a capture of the tenant after the run.</p></header>'
            + section("The change", "Each chart and list says what it shows, why it matters and what to do.", charts, stats)
            + (section("Look at these", "Worst first.", lists, []) if lists else "")
            + f'</main>{site_footer(base=SITE, local=True)}<script>{UI_JS}</script></body></html>')


def sample_doc():
    before = {"location": {f"TB_LOC_{i}": {"name": f"Site {i}"} for i in range(1, 4)},
              "job_profile": {f"TB_JP_{i}": {"title": f"Role {i}", "grade": "G1"} for i in range(1, 6)}}
    after = json.loads(json.dumps(before))
    after["location"]["TB_LOC_4"] = {"name": "Site 4"}
    after["location"]["TB_LOC_5"] = {"name": "Site 5"}
    after["job_profile"]["TB_JP_2"]["grade"] = "G2"
    after["job_profile"]["TB_JP_6"] = {"title": "Role 6", "grade": "G2"}
    after["job_profile"]["TB_JP_5"]["title"] = "Role 5 (renamed elsewhere)"
    del after["location"]["TB_LOC_3"]
    before["job_family"] = {"TB_JF_1": {"name": "Family 1", "_unowned": {"job profiles in the family": 5}}}
    after["job_family"] = {"TB_JF_1": {"name": "Family 1", "_unowned": {"job profiles in the family": 6}}}
    doc = summary(diff(before, after, {"location": {"TB_LOC_4", "TB_LOC_5"}, "job_profile": {"TB_JP_2", "TB_JP_6"}},
                       {"job_family": {"job profiles in the family"}}))
    doc["run"] = {"before_read_at": "2026-12-01T09:00:05Z", "after_read_at": "2026-12-01T09:02:40Z", "page_reads": 4}
    doc["health"] = {"after": {"score": 71, "band": "Fair", "coverage": 0.62, "cap": None},
                     "before": {"score": 74, "band": "Fair", "coverage": 0.62, "cap": None},
                     "worse": [{"check": "HC-SAMPLE-1", "title": "Job profiles without a grade", "from": "green", "to": "amber",
                                "why_it_matters": "A job with no grade cannot be checked against a pay range.",
                                "next_step": "Give each new job profile its grade."}], "timing": []}
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score"); s.add_argument("run_dir"); s.add_argument("--after", required=True)
    s.add_argument("--before"); s.add_argument("--as-of")
    p = sub.add_parser("page"); p.add_argument("run_dir", nargs="?"); p.add_argument("--sample", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "score":
        doc = score(a.run_dir, a.after, a.before, a.as_of)
        print(f"wrote {os.path.join(a.run_dir, 'before_after.json')}")   # the numbers stay in the file
        h = doc["health"]
        return 0 if h["after"]["score"] is not None and not h["timing"] else 1
    if a.sample:
        sys.stdout.write(page(sample_doc(), sample=True))
    elif a.run_dir:
        sys.stdout.write(page(json.load(open(os.path.join(a.run_dir, "before_after.json"), encoding="utf-8"))))
    else:
        ap.error("give a run dir or --sample")
    return 0


if __name__ == "__main__":
    sys.exit(main())
