"""The package menu page (TB-011). Stdlib only.

    python3 -m tb.cli menu <runs_dir> <out.html>      e.g. menu /mnt/project-files/tenant-build/runs/ <store>/menu.html

One self-contained page: every package with what it loads, what it waits for and its report pack; every step with its
method and status; and the last run that touched each step (plan or apply, when, the run id, and its counts). The
runs come from the unsealed run folders in the private store (tenantbuild/fetch_run.sh), so the page describes a
tenant and is written outside the repository. A form at the top builds a request file for the packages and steps a
person ticks (plan or apply, the tenant fingerprint, an optional sealed input per step and a batch), to save as
tenantbuild/requests/NNNN-<name>.json. The page loads nothing from the network.
"""
import html, json, os

from .runner import catalogue

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.realpath(os.path.dirname(HERE))


def runs(runs_dir):
    """[(run_id, report)] for every run folder holding a report.json, oldest first."""
    out = []
    for name in sorted(os.listdir(runs_dir)) if os.path.isdir(runs_dir) else []:
        p = os.path.join(runs_dir, name, "report.json")
        if os.path.isfile(p):
            try:
                rep = json.load(open(p))
            except ValueError:
                continue
            if isinstance(rep, dict):
                out.append((name, rep))
    return sorted(out, key=lambda r: (r[1].get("started") or "", r[0]))


def last_runs(all_runs):
    """{(package, step): {run, command, started, ok, counts, result}} from the newest run that touched the step."""
    last = {}
    for run_id, rep in all_runs:
        for s in rep.get("steps", []):
            last[(rep.get("package"), s.get("step"))] = {
                "run": run_id, "command": rep.get("command"), "started": rep.get("started"), "ok": rep.get("ok"),
                "counts": s.get("counts") or {}, "result": s.get("result"), "batch": s.get("batch")}
    return last


def _counts(c):
    return ", ".join(f"{k} {v}" for k, v in c.items() if v) or "nothing to do"


def page(all_runs, title="Tenant Build: package menu"):
    cat, last = catalogue(), last_runs(all_runs)
    e = html.escape
    rows = []
    for p in cat["packages"]:
        rows.append(f'<section><h2><label><input type="checkbox" class="pkg" value="{e(p["id"])}"> {e(p["name"])}</label></h2>'
                    f'<p>{e(p.get("what", ""))}</p><p class="meta">Waits for: {e(", ".join(p["depends_on"]) or "nothing")}'
                    f' · Report pack: {e(p.get("report_pack") or "none")}</p><table><thead><tr><th></th><th>Step</th>'
                    '<th>Method</th><th>Status</th><th>Last run</th><th>Result</th></tr></thead><tbody>')
        for s in p["steps"]:
            r = last.get((p["id"], s["id"]))
            when = (f'{e(r["command"] or "")} {e((r["started"] or "")[:16].replace("T", " "))} · run {e(r["run"])}'
                    + (f' · batch {e(str(r["batch"].get("number")))} of {e(str(r["batch"].get("of")))}' if isinstance(r.get("batch"), dict) else "")) if r else "never run"
            res = e(r["result"]) if r and r.get("result") else e(_counts(r["counts"])) if r else ""
            flag = "" if not r else ' class="ok"' if r.get("ok") else ' class="bad"'
            rows.append(f'<tr><td><input type="checkbox" class="step" data-pkg="{e(p["id"])}" value="{e(s["id"])}"'
                        f'{"" if s["status"] == "ready" else " disabled"}></td><td>{e(s["id"])}</td><td>{e(s["method"])}</td>'
                        f'<td>{e(s["status"])}</td><td{flag}>{when}</td><td>{res}</td></tr>')
        rows.append("</tbody></table></section>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><style>
:root{{--bg:#fff;--fg:#1d1d1f;--muted:#5f6368;--line:#e3e3e3;--ok:#1a7f37;--bad:#b42318;--panel:#f6f7f9}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151515;--fg:#ececec;--muted:#a0a0a0;--line:#333;--ok:#4ac26b;--bad:#ff7b72;--panel:#1f1f1f}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:16px}}
h1{{font-size:22px}}h2{{font-size:17px;margin:24px 0 4px}}.meta{{color:var(--muted);font-size:13px}}
table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}}
td.ok{{color:var(--ok)}}td.bad{{color:var(--bad)}}.panel{{background:var(--panel);padding:12px;border-radius:8px}}
textarea{{width:100%;min-height:140px;font:13px ui-monospace,monospace;background:var(--bg);color:var(--fg)}}
input[type=text],input[type=number],select{{background:var(--bg);color:var(--fg);border:1px solid var(--line);padding:4px}}
.wrap{{overflow-x:auto}}</style></head><body>
<h1>{e(title)}</h1>
<div class="panel"><p>Tick a package or its ready steps, then copy the request into <code>tenantbuild/requests/NNNN-&lt;name&gt;.json</code> on a branch.</p>
<label>Command <select id="cmd"><option>plan</option><option>apply</option></select></label>
<label>Tenant fingerprint <input type="text" id="tenant" size="14" placeholder="12 hex"></label>
<label>Max writes <input type="number" id="max" value="25" min="1" max="1000"></label>
<label>Batch size <input type="number" id="bsize" min="1" max="1000"></label>
<label>Batch number <input type="number" id="bnum" min="1"></label>
<label>Sealed input (inputs/&lt;name&gt;.csv.cms, for the one step ticked) <input type="text" id="data" size="34"></label>
<textarea id="out" readonly aria-label="Request file"></textarea></div>
<div class="wrap">{"".join(rows)}</div>
<script>
function build(){{
  const steps=[...document.querySelectorAll('input.step:checked')];
  const pkgs=[...new Set([...document.querySelectorAll('input.pkg:checked')].map(x=>x.value).concat(steps.map(x=>x.dataset.pkg)))];
  const cmd=document.getElementById('cmd').value, reqs=pkgs.map(p=>{{
    const r={{command:cmd,tenant:document.getElementById('tenant').value.trim(),package:p}};
    const s=steps.filter(x=>x.dataset.pkg===p).map(x=>x.value); if(s.length) r.steps=s;
    if(cmd==='apply'){{r.apply=true;r.max_writes=Number(document.getElementById('max').value)||25;}}
    const bs=Number(document.getElementById('bsize').value), bn=Number(document.getElementById('bnum').value);
    if(bs&&bn) r.batch={{size:bs,number:bn}};
    const d=document.getElementById('data').value.trim(); if(d&&s.length===1) r.data={{[s[0]]:d}};
    return r;}});
  document.getElementById('out').value=reqs.length?reqs.map(r=>JSON.stringify(r,null,1)).join('\\n\\n// next request file\\n\\n'):'';
}}
document.addEventListener('change',build);document.addEventListener('input',build);build();
</script></body></html>
"""


def write(runs_dir, out):
    """The page describes the tenant's runs, so it is written outside the repository."""
    full = os.path.realpath(out)
    if full == REPO or full.startswith(REPO + os.sep):
        raise ValueError(f"{out} is inside the repository: write the menu page to the private store")
    os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
    open(full, "w").write(page(runs(runs_dir)))
