"""Dry run of an industry solution against a tenant (IND-016). Stdlib only. Reads, never writes.

    request: {"command": "dryrun", "tenant": "<fingerprint>", "solution": "saas", "components"?: [...]}

For every load file of industry/solutions/<solution>/ (the component's file and its `also` files, in the solution's
build order) the report says one of:
  would_load      Tenant Build has a ready api step for the file: its rows were read through the step's template and
                  planned against what the tenant holds now (create, update or same), with nothing blocked or rejected
  would_fail      the same plan found rows the template rejects or the plan blocks, each with its reason
  not_supported   Tenant Build cannot load the file yet: a guided step (no web service, a person builds it), an eib
                  step (a person loads the file), a step that is only planned, or no step at all; the reason says which
The plan is runner.plan_step, the code an apply uses, so a file reported would_load is what an apply would send,
except that a draft step (a business process that waits on people) is sent only for keys named in confirm_drafts: its
warning says so in report.json and in summary.md. A would_fail carries cause "file" (the solution's rows or file) or
"environment" (a tenant read or a Workday schema that failed, which says nothing about the file). The
dry run is built with a client made with apply=False (tb/__main__.py), which refuses any write before a byte is sent,
and this module never calls a write. A real load is a separate plan/apply request per package, which needs the
owner's go-ahead on a decision card.

Solution files are fictional, in our own words (industry/README.md), and are read only from
industry/solutions/<solution>/, by the file names the solution's solution.json lists. Customer files never come this
way: they go through tb/inputs.py.
"""
import importlib, json, os, re
from . import runner, template as T
from .client import auto_complete_allowed, write_ops

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOLUTIONS = os.path.join(os.path.dirname(HERE), "industry", "solutions")
NAME = re.compile(r"[a-z][a-z_-]{0,40}")
FILE = re.compile(r"[a-z0-9_]{1,60}\.csv")


class DryRunError(ValueError):
    pass


ENV_SCHEMA = "Workday's schema is not available"
ENV_NOTE = "tenant or environment, not the file: "


def solution(name):
    if not NAME.fullmatch(str(name or "")):
        raise DryRunError("solution must be a solution folder name (lower-case letters, _ and -)")
    d = os.path.join(SOLUTIONS, name)
    if os.path.realpath(d) != os.path.join(os.path.realpath(SOLUTIONS), name) or not os.path.isfile(os.path.join(d, "solution.json")):
        raise DryRunError(f"no solution {name} in industry/solutions")
    return d, json.load(open(os.path.join(d, "solution.json"), encoding="utf-8"))


def read_file(folder, name):
    if not FILE.fullmatch(name):
        raise DryRunError(f"{name} is not a plain CSV file name")
    p = os.path.realpath(os.path.join(folder, name))
    if os.path.dirname(p) != os.path.realpath(folder) or os.path.islink(os.path.join(folder, name)):
        raise DryRunError(f"{name} must sit in the solution folder")
    return open(p, encoding="utf-8-sig").read()


def steps():
    return {f"{p['id']}.{s['id']}": s for p in runner.catalogue()["packages"] for s in p["steps"]}


def files_of(comp):
    out = [comp["file"]] if comp.get("file") else []
    return out + [f for f in comp.get("also") or [] if f not in out]


def step_for(comp, fname, all_steps):
    """The Tenant Build step that loads this file: the component's own step for its main file, and for an `also` file
    the step of the same package whose demo file has the same name. None when Tenant Build has no step for it."""
    tb = comp.get("tb")
    if not tb or tb not in all_steps:
        return None, None
    if fname == comp.get("file"):
        return tb, all_steps[tb]
    pkg = tb.split(".")[0]
    for sid, s in all_steps.items():
        if sid.startswith(pkg + ".") and os.path.basename(s.get("demo") or "") == fname:
            return sid, s
    return None, None


def unsupported(comp, sid, step, ops):
    m = comp.get("method")
    if step is None:
        if m == "guided":
            return "guided: Workday has no web service for it; a person builds it from the solution's checklist"
        if m == "integration":
            return "integration: loaded by an integration the engine builds, not by Tenant Build"
        if m == "delivered":
            return "delivered: Workday ships it"
        return f"Tenant Build has no step or template for this {m} file yet"
    if step["status"] != "ready":
        return f"step {sid} ({step['method']}) is {step['status']}: Tenant Build cannot load it yet"
    if step["method"] == "guided":
        return f"guided: step {sid} is a checklist a person follows in Workday (no web service)"
    if step["method"] == "eib":
        return f"eib: step {sid} turns the file into an EIB a person loads (SEC-002 human_only or not on ops.json)"
    if step["method"] != "api":
        return f"step {sid} is a {step['method']} step"
    if not step.get("template"):
        return f"step {sid} has no template"
    if step["operation"] not in ops:
        return f"step {sid}: {step['operation']} is not on ops.json"
    return None


def plan_file(client, req, sid, step, text, cache):
    tmpl = T.load(step["template"])
    adapter = importlib.import_module(f".objects.{tmpl['object']}", __package__)
    try:
        rows, rejects = T.read(tmpl, text)
    except ValueError as e:   # a header the template does not know fails the whole file
        return {"result": "would_fail", "reasons": [str(e)[:300]], "rows": 0}
    for col, val in (step.get("fixed") or {}).items():
        bad = [r for r in rows if r["values"].get(col) != val]
        rows = [r for r in rows if r not in bad]
        rejects += [{"line": r["line"], "key": T.row_key(tmpl, r["values"]),
                     "errors": [f"{col}: step {sid} loads only {val}, not {r['values'].get(col)}"]} for r in bad]
    svc = step["operation"].split(".")[0]
    key = (svc, tmpl["object"])
    if key not in cache:   # one read of the tenant per object, shared by every file that loads it
        cache[key] = runner.read_all(client, svc, adapter)
    existing, seen = cache[key]
    if hasattr(adapter, "arrange"):
        rows, more = adapter.arrange(rows, existing, {r.get("key") for r in rejects})
        rejects += more
    op = step["operation"]
    auto = auto_complete_allowed(op, req.get("tenant"))
    draft = write_ops()[op].get("tier") == "draft_only" and not auto
    # a draft write is planned as an apply would plan it once confirmed: whether it is sent is the apply's question
    items = runner.plan_step(step, rows, existing, seen, adapter, tmpl, {**req, "_auto_complete": auto, "_draft": False})
    if draft:
        for i in items:
            if i["action"] in ("create", "update"):
                i["warnings"].append("an apply opens a business process that waits on people (Auto_Complete false) "
                                     "and sends it only when the request names this key in confirm_drafts")
    counts = {a: sum(1 for i in items if i["action"] == a) for a in ("create", "update", "same", "blocked")}
    reasons = [f"line {r.get('line')} {r.get('key')}: {'; '.join(r.get('errors', []))}" for r in sorted(rejects, key=lambda x: x.get("line", 0))]
    blocked = [i for i in items if i["action"] == "blocked"]
    reasons += [f"line {i['line']} {i['key']}: {i['reason']}" for i in blocked]
    # a schema Workday would not serve blocks every row: that is the environment, not the file's data
    env = bool(blocked) and not rejects and all(str(i.get("reason", "")).startswith(ENV_SCHEMA) for i in blocked)
    return {"result": "would_fail" if reasons else "would_load", "step": sid, "operation": op, "rows": len(rows),
            **({"cause": "environment"} if env else {"cause": "file"} if reasons else {}),
            "rejected": len(rejects), "counts": counts, "reasons": reasons[:50],
            "warnings": sorted({w for i in items for w in i["warnings"]})[:50],
            "items": [{k: v for k, v in i.items() if k not in ("request", "want")} for i in items]}


def run(client, req, out):
    """Write report.json and summary.md to out. Returns 0 when every file the dry run could plan would load."""
    os.makedirs(out, exist_ok=True)
    folder, sol = solution(req.get("solution"))
    only = req.get("components")
    if only is not None:
        known = {c["id"] for c in sol["components"]}
        if not isinstance(only, list) or not only or not all(isinstance(c, str) for c in only):
            raise DryRunError("components must be a non-empty list of component ids")
        unknown = sorted(set(only) - known)
        if unknown:
            raise DryRunError(f"no component {', '.join(unknown)} in solution {req.get('solution')}")
    all_steps, ops, cache = steps(), write_ops(), {}
    report = {"command": "dryrun", "solution": sol.get("industry"), "started": runner.now(), "files": []}
    for comp in sol["components"]:
        if only and comp["id"] not in only:
            continue
        for fname in files_of(comp):
            sid, step = step_for(comp, fname, all_steps)
            rec = {"component": comp["id"], "file": fname, "method": comp.get("method")}
            why = unsupported(comp, sid, step, ops)
            if why:   # decided by the catalogue alone: the file need not exist or be read
                rec.update(result="not_supported", reason=why)
            else:
                try:
                    text = read_file(folder, fname)
                except (DryRunError, OSError) as e:   # the solution's own file is missing or not allowed
                    rec.update(result="would_fail", cause="file", reasons=[f"{type(e).__name__}: {e}"[:300]])
                else:
                    try:
                        rec.update(plan_file(client, req, sid, step, text, cache))
                    except Exception as e:   # a tenant read that fails says nothing about the file; reported, never a write
                        rec.update(result="would_fail", cause="environment",
                                   reasons=[ENV_NOTE + f"{type(e).__name__}: {e}"[:300]])
            report["files"].append(rec)
            print(json.dumps({"file": fname, "result": rec["result"], **({"counts": rec["counts"]} if "counts" in rec else {})}))
    report["totals"] = {k: sum(1 for f in report["files"] if f["result"] == k) for k in ("would_load", "would_fail", "not_supported")}
    report["finished"], report["calls"] = runner.now(), getattr(client, "calls", None)
    report["ok"] = report["totals"]["would_fail"] == 0
    json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1)
    open(os.path.join(out, "summary.md"), "w").write(summary(report))
    return 0 if report["ok"] else 1


def summary(report):
    lines = [f"# Dry run: {report['solution']} solution", "",
             "Nothing was written to the tenant. " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in report["totals"].items()) + ".", "",
             "| Component | File | Result | Detail |", "| --- | --- | --- | --- |"]
    for f in report["files"]:
        if f["result"] == "not_supported":
            d = f["reason"]
        elif f["result"] == "would_load":
            d = ", ".join(f"{v} {k}" for k, v in f["counts"].items() if v) or "no rows"
            if f.get("warnings"):
                d += "; warning: " + "; ".join(f["warnings"][:2])
        else:
            d = "; ".join(f.get("reasons", [])[:3])
            if f.get("cause") == "environment" and not d.startswith(ENV_NOTE):
                d = ENV_NOTE + d
        lines.append(f"| {f['component']} | {f['file']} | {f['result'].replace('_', ' ')} | {d.replace('|', '/')} |")
    return "\n".join(lines) + "\n"
