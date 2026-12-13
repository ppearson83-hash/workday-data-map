"""AI-015: check one knowledge base against Workday's public operation directory, and say what drifted.

    python3 -m kb.drift psa                       # report only; exit 0, prints the report
    python3 -m kb.drift psa --write               # also restore rows and update kb/drift_state/psa.json
    python3 -m kb.drift psa --baseline-ref <sha>  # compare with the KB file as it was at that commit
    python3 -m kb.drift psa --log calls.json --report report.md --summary summary.json

Source: one metadata call, GET operations/index.html on Workday's public API directory (the same host Tenant Build
fetches WSDLs from, TB-012). It lists every SOAP operation with its service and current version. No tenant is called,
no token is used, and no record is read. Every call is written to the call log (URL, status, bytes, sha256, time).

What it compares, for the KB's SOAP operations (first slice: the PSA KB's apis/operations.csv):
  - restore: a row in the baseline (the last reviewed KB file) that the KB file lacks while the directory still lists
    the operation. The baseline is the KB file at the commit the state file names (baseline_commit), or at
    --baseline-ref, or a file given with --baseline. With --write the row goes back exactly as it was, and the report
    names the source call that shows the operation exists. A run that writes the state file moves baseline_commit to
    the commit it ran on. To accept a deliberate removal, set baseline_commit to a commit that has it.
  - gone upstream: a KB operation the directory no longer lists under its service. Reported and recorded in the
    state file; the row is not removed (a person decides).
  - source change: per service, the directory's version and operation count against kb/drift_state/<kb>.json.
    The state file holds counts, versions and a hash of the names, never the names themselves: the repository keeps no
    copy of Workday's catalogue beyond the ids the KB already holds.

When nothing differs the run says "no drift" with the date and changes no file, so the job opens no pull request.
"""
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from kb import gen_manifest, snapshot

csv.field_size_limit(sys.maxsize)

HOST = "https://community.workday.com/sites/default/files/file-hosting/productionapi/"
OPS_URL = HOST + "operations/index.html"
MAX_BYTES = 20_000_000
STATE_DIR = snapshot.REPO / "kb" / "drift_state"
# One KB in the first slice. The file and its key columns; protocol filters the rows the directory can confirm.
KBS = {"psa": {"file": "apis/operations.csv", "service": "service", "operation": "operation", "protocol": "SOAP"}}
LINK = re.compile(r'href="\.\./([A-Za-z_]+)/(v\d{1,3}\.\d{1,2})/([A-Za-z0-9_-]+)\.html"')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError(f"{req.full_url} redirected (HTTP {code}); redirects are not followed")


def fetch(url, log):
    """GET one public directory page. Only HOST, no redirects, size-capped; the call goes in the log."""
    if not url.startswith(HOST):
        raise RuntimeError("kb.drift reads only Workday's public API directory")
    t0 = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "workday-data-map-kb-drift/1.0"})
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=120) as r:
        body = r.read(MAX_BYTES + 1)
        status = r.status
    if len(body) > MAX_BYTES:
        raise RuntimeError("the directory page is larger than expected")
    log.append({"call": f"GET {url}", "status": status, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                "secs": round(time.time() - t0, 2), "kind": "metadata (public directory, no tenant, no token)"})
    return body.decode("utf-8", "replace")


def parse_directory(html):
    """{(service, operation): version} from the operations index. A link to <Service>/<v>/<Service>.html is the
    service page, not an operation."""
    out = {}
    for svc, ver, op in LINK.findall(html):
        if op != svc:
            out[(svc, op)] = ver
    return out


def read_csv(text):
    rows = list(csv.reader(io.StringIO(text)))
    return rows[0], rows[1:]


def write_csv(head, rows):
    o = io.StringIO()
    csv.writer(o, lineterminator="\n").writerows([head] + rows)
    return o.getvalue()


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def baseline_text(kb, rel, baseline=None, ref=None, repo=None):
    """The last reviewed KB file: a file given with --baseline, else the file at `ref` (--baseline-ref, or the state
    file's baseline_commit, or HEAD when the state names none). HEAD alone could never differ from a checkout of
    main, so the scheduled job compares with the recorded commit (AI-015 review)."""
    if baseline:
        return Path(baseline).read_text()
    ref = ref or "HEAD"
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}|HEAD", ref):
        raise SystemExit(f"--baseline-ref must be a commit sha, not {ref!r}")
    return git(repo or snapshot.REPO, "show", f"{ref}:kb/snapshot/{kb}/{rel}")


def names_sha(names):
    return hashlib.sha256("\n".join(sorted(names)).encode()).hexdigest()


def compare(kb, kb_text, base_text, directory, state):
    """The findings, without touching any file."""
    cfg = KBS[kb]
    head, rows = read_csv(kb_text)
    bhead, brows = read_csv(base_text)
    if bhead != head:
        raise SystemExit(f"{kb}: the KB file's columns differ from the baseline's; review that change first")
    i_s, i_o, i_p = head.index(cfg["service"]), head.index(cfg["operation"]), head.index("protocol")
    key = lambda r: (r[i_s], r[i_o])
    soap = lambda r: r[i_p] == cfg["protocol"]
    have = {key(r) for r in rows}
    restore = []
    for n, r in enumerate(brows):
        if soap(r) and key(r) not in have and key(r) in directory:
            s, o = key(r)
            restore.append({"index": n, "row": r, "op_id": r[0],
                            "source_call": f"GET {OPS_URL} lists {s}/{directory[(s, o)]}/{o}.html"})
    dropped = [r[0] for r in brows if soap(r) and key(r) not in have and key(r) not in directory]
    gone = sorted(r[0] for r in rows if soap(r) and key(r) not in directory)
    services = sorted({r[i_s] for r in rows + brows if soap(r)})
    source = {}
    for s in services:
        ops = [o for (sv, o) in directory if sv == s]
        vers = sorted({v for (sv, _), v in directory.items() if sv == s})
        source[s] = {"version": ", ".join(vers) or "not listed", "operations": len(ops), "names_sha256": names_sha(ops)}
    old = (state or {}).get("services", {})
    changed = {s: {"was": old.get(s), "now": source[s]} for s in services if old.get(s) != source[s]}
    old_gone = (state or {}).get("gone_upstream", [])
    return {"kb": kb, "file": cfg["file"], "restore": restore, "dropped_everywhere": dropped, "gone_upstream": gone,
            "gone_upstream_changed": gone != old_gone, "source": source, "source_changed": changed,
            "drift": bool(restore or changed or gone != old_gone)}


def apply(found, kb_dir, kb_text, config_path, hash_list_path, state_path, head_commit):
    """Restore rows in baseline order, then regenerate the KB manifest and its SNAPSHOT.json entry, then the state."""
    kb, rel = found["kb"], found["file"]
    head, rows = read_csv(kb_text)
    if found["restore"]:
        # insert each restored row after the nearest earlier baseline row that is present
        out = list(rows)
        for r in sorted(found["restore"], key=lambda x: x["index"]):
            ids = [x[0] for x in out]
            prev = [x[0] for x in found["_baseline_rows"][:r["index"]]]
            at = 0
            for pid in reversed(prev):
                if pid in ids:
                    at = ids.index(pid) + 1
                    break
            out.insert(at, r["row"])
        (kb_dir / rel).write_text(write_csv(head, out))
        man = gen_manifest.generate(config_path, kb_dir)
        (kb_dir / "kb_manifest.json").write_text(json.dumps(man, indent=1, ensure_ascii=False) + "\n")
        hl = json.loads(hash_list_path.read_text())
        e = hl[kb]
        e["files"][rel]["sha256"] = snapshot.sha256(kb_dir / rel)
        e["snapshot_sha256"] = snapshot.tree_sha(kb_dir)
        e["manifest_sha256"] = snapshot.sha256(kb_dir / "kb_manifest.json")
        hash_list_path.write_text(json.dumps(hl, indent=1) + "\n")
    if found["source_changed"] or found["gone_upstream_changed"]:
        prev_baseline = json.loads(state_path.read_text()).get("baseline_commit") if state_path.exists() else None
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state = {"kb": kb, "file": rel, "source": OPS_URL,
                 "_doc": "AI-015: what kb.drift last saw in Workday's public operation directory for this KB's SOAP "
                         "services. Counts, versions and a hash of the names only (no catalogue copy). "
                         "baseline_commit: the commit whose KB file is the last reviewed one; rows it has that the KB "
                         "lacks are restored. Set it to a later commit to accept a deliberate removal.",
                 # a run that restored rows keeps the old baseline: head_commit lacks them, so moving it would
                 # forget the restore if the master drops them again
                 "baseline_commit": prev_baseline if (found["restore"] and prev_baseline) else head_commit,
                 "services": found["source"], "gone_upstream": found["gone_upstream"]}
        state_path.write_text(json.dumps(state, indent=1) + "\n")


def report(found, calls, today):
    kb = found["kb"]
    if not found["drift"]:
        return f"# KB drift: {kb}\n\nNo drift on {today}: every {kb} SOAP operation is listed in Workday's operation directory, and the directory's counts and versions match kb/drift_state/{kb}.json.\n"
    out = [f"# KB drift: {kb} ({today})", ""]
    if found["restore"]:
        out += [f"## Restored rows ({len(found['restore'])})", "", "| Operation | Source call |", "|---|---|"]
        out += [f"| `{r['op_id']}` | {r['source_call']} |" for r in found["restore"]] + [""]
        out += [f"The rows go back into the snapshot only. Fix the {kb} KB master too (the research thread's folder), "
                "or the next `python3 -m kb.refresh` copies the master back and drops them again.", ""]
    if found["gone_upstream_changed"]:
        out += ["## Operations the directory no longer lists", "",
                "Kept in the KB; a person decides whether to remove or rename them.", ""]
        out += [f"- `{g}`" for g in found["gone_upstream"]] or ["- none now"]
        out += [""]
    if found["source_changed"]:
        out += ["## Source changes by service", "", "| Service | Was | Now |", "|---|---|---|"]
        for s, c in found["source_changed"].items():
            was = c["was"] and f"{c['was']['version']}, {c['was']['operations']} ops"
            out.append(f"| {s} | {was or 'not recorded'} | {c['now']['version']}, {c['now']['operations']} ops |")
        out += [""]
    if found["dropped_everywhere"]:
        out += ["## Not restored", "", "In the baseline, missing from the KB and not in the directory either:", ""]
        out += [f"- `{d}`" for d in found["dropped_everywhere"]] + [""]
    out += ["## Calls made", "", "| Call | Status | Bytes |", "|---|---|---|"]
    out += [f"| {c['call']} | {c['status']} | {c['bytes']} |" for c in calls]
    return "\n".join(out) + "\n"


def run(kb, *, kb_dir=None, baseline=None, baseline_ref=None, write=False, directory_html=None, state_path=None,
        config_path=None, hash_list_path=None, today=None, repo=None):
    cfg = KBS[kb]
    kb_dir = Path(kb_dir) if kb_dir else snapshot.kb_dir(kb)
    state_path = Path(state_path) if state_path else STATE_DIR / f"{kb}.json"
    calls = []
    html = directory_html if directory_html is not None else fetch(OPS_URL, calls)
    directory = parse_directory(html)
    if len(directory) < 500:
        raise SystemExit(f"the operation directory listed only {len(directory)} operations; refusing to compare")
    kb_text = (kb_dir / cfg["file"]).read_text()
    state = json.loads(state_path.read_text()) if state_path.exists() else None
    repo = Path(repo) if repo else snapshot.REPO
    base_text = baseline_text(kb, cfg["file"], baseline, baseline_ref or (state or {}).get("baseline_commit"), repo)
    found = compare(kb, kb_text, base_text, directory, state)
    found["_baseline_rows"] = read_csv(base_text)[1]
    if write and found["drift"]:
        apply(found, kb_dir, kb_text, Path(config_path) if config_path else snapshot.config_path(kb),
              Path(hash_list_path) if hash_list_path else snapshot.HASH_LIST, state_path,
              git(repo, "rev-parse", "HEAD").strip())
    found.pop("_baseline_rows")
    today = today or dt.date.today().isoformat()
    return found, calls, report(found, calls, today)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("kb", choices=sorted(KBS))
    ap.add_argument("--write", action="store_true", help="restore rows and update the state file")
    ap.add_argument("--baseline", help="the last reviewed KB file (default: the KB file at the state's baseline_commit)")
    ap.add_argument("--baseline-ref", help="compare with the KB file at this commit sha instead")
    ap.add_argument("--log", help="write the call log (JSON) here")
    ap.add_argument("--report", help="write the report (Markdown) here")
    ap.add_argument("--summary", help="write the findings (JSON) here")
    a = ap.parse_args(argv)
    found, calls, md = run(a.kb, baseline=a.baseline, baseline_ref=a.baseline_ref, write=a.write)
    if a.log:
        Path(a.log).write_text(json.dumps(calls, indent=1) + "\n")
    if a.report:
        Path(a.report).write_text(md)
    if a.summary:
        Path(a.summary).write_text(json.dumps({k: v for k, v in found.items()}, indent=1, default=str) + "\n")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
