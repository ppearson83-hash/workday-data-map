"""PSA-025: record the PSA load's Workday payloads from a tenant into the private capture store, read only.

    python3 blueprint/psa/load/record.py plan --company <Company_Reference_ID> --from YYYY-MM-DD --to YYYY-MM-DD
    python3 blueprint/psa/load/record.py assemble <store> --out <payload dir> --run-by "<role>" [--bulk-run <run id>]

The recorder opens no connection of its own and holds no credential. The reads go through the two routes that already
exist and are already read only (SEC-001, SEC-034, CONN-002):
  - the six SOAP Get_ operations as the signed-in person, with the Tenant Atlas live tool tenant_soap_get; each page
    is saved to the store with `python3 health/capture.py put <store> tenant_soap_get <args> <response>` (put refuses
    any tool that is not a read, and any SOAP operation that is not a Get_);
  - the three PSA reports (RaaS) with a capture request (capture/bulk.py, GET only): through the read broker when the
    request names a read-only service-account connection, else the capture job's settings. Its artifact goes into
    <store>/bulk/<run>/ with capture/fetch_artifact.sh. A report run by the signed-in person with tenant_run_report and
    saved with put is used too.

`plan` prints those calls and the capture request. `assemble` reads only files in the store (the network is switched
off while it runs), checks every query is complete (pages followed from the first through each next_cursor, none
re-saved with different rows, none off the chain, all captured within --window-hours; the three reports from one bulk
run, same company and end date), turns the recorded shapes into the payload files extract.py reads
(one per source, {"operation", "request", "pages"} or {"report", "prompts", "Report_Entry"}), and writes them, with
recording.json, to --out. The store and --out must be under the private store (/mnt/project-files, or PSA_RECORD_ROOT),
never in a repository (SEC-003). Every run, refused ones too, appends one line to <store>/psa_recordings.jsonl: when,
who ran it (a role in lower-case words, never a personal name), the recorded calls and bulk run it used, the capture
window, and each payload's sha256 and row count. No row values are printed or logged.

Limit: the SOAP pages are separate requests with no As_Of_Entry_Moment (the live tool builds the response filter), so
a change in the tenant while the pages are read can move a row between pages. The total check catches a row added or
removed; record when the tenant is quiet, and keep the window short.

Shapes it normalises (confirm against the first live recording; the README lists what to check):
  - live SOAP (mcp/live.js xmlToJson): an ID is {"<type>": "<value>"} and attributes are "@name" keys; payloads use
    {"type", "value"} IDs and drop attributes (a reference's descriptor is a name, and the load never needs it);
  - RaaS JSON: a reference is {"id": <WID>, "descriptor": ...}; payloads hold {"ID": [{"type": "WID", "value": ...}]}.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import zlib
import hashlib
import json
import os
import re
import socket
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

# The reads, one per payload file extract.py needs. `request` is what the payload says was asked for (extract.py loads
# contracts as approved only when it says Contract_Status_Reference = Approved), and `request_xml` is that same ask
# as the tool sends it: a test keeps the two in step.
SOAP = [
    {'file': 'Get_Customers.json', 'service': 'Revenue_Management', 'operation': 'Get_Customers', 'element': 'Customer',
     'request': {}, 'request_xml': ''},
    {'file': 'Get_Customer_Contracts.json', 'service': 'Revenue_Management', 'operation': 'Get_Customer_Contracts',
     'element': 'Customer_Contract', 'request': {'Contract_Status_Reference': 'Approved'},
     'request_xml': '<wd:Request_Criteria><wd:Contract_Status_Reference><wd:ID wd:type="Document_Status_ID">Approved'
                    '</wd:ID></wd:Contract_Status_Reference></wd:Request_Criteria>'},
    {'file': 'Get_Projects.json', 'service': 'Resource_Management', 'operation': 'Get_Projects', 'element': 'Project',
     'request': {}, 'request_xml': ''},
    {'file': 'Get_Contract_Rate_Sheets.json', 'service': 'Revenue_Management', 'operation': 'Get_Contract_Rate_Sheets',
     'element': 'Contract_Rate_Sheet', 'request': {}, 'request_xml': ''},
    {'file': 'Get_Project_Plans.json', 'service': 'Resource_Management', 'operation': 'Get_Project_Plans',
     'element': 'Project_Plan', 'request': {}, 'request_xml': ''},
    {'file': 'Get_Customer_Invoices.json', 'service': 'Revenue_Management', 'operation': 'Get_Customer_Invoices',
     'element': 'Customer_Invoice', 'request': {}, 'request_xml': ''},
]
# The PSA reports (blueprint/psa/source_map/raas_reports.csv). Prompt names follow the report definitions; the
# report owner is never named here: {{tenant:report_owner}} is filled by the capture job or the broker.
RAAS = [
    {'file': 'PSA_Project_Time.json', 'report': 'PSA_Project_Time', 'prompts': ('Company', 'Date_From', 'Date_To')},
    {'file': 'PSA_Billable_Transactions.json', 'report': 'PSA_Billable_Transactions',
     'prompts': ('Company', 'Last_Functionally_Updated_From', 'Last_Functionally_Updated_To')},
    {'file': 'PSA_Invoice_Proposals.json', 'report': 'PSA_Invoice_Proposals',
     'prompts': ('Company', 'Invoice_Date_From', 'Invoice_Date_To')},
]
OWNER = '{{tenant:report_owner}}'
WID = re.compile(r'[0-9a-f]{32}')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
SOAP_COUNT = 25


class RecordError(Exception):
    """The store cannot give a complete, trustworthy payload. Nothing is written."""


# ------------------------------------------------------------------ plan

def soap_args(s: dict, cursor: str | None = None) -> dict:
    a = {'service': s['service'], 'operation': s['operation'], 'count': SOAP_COUNT}
    if s['request_xml']:
        a['request_xml'] = s['request_xml']
    if cursor:
        a['cursor'] = cursor
    return a


def plan(company: str, date_from: str, date_to: str) -> dict:
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', company) or not DATE.fullmatch(date_from) or not DATE.fullmatch(date_to):
        raise RecordError('company must be a reference id, and the dates YYYY-MM-DD')
    items = []
    for r in RAAS:
        items.append({'name': 'psa025_' + r['report'].lower(), 'report': f"{OWNER}/{r['report']}",
                      'params': dict(zip(r['prompts'], (company, date_from, date_to)))})
    return {
        'signed_in_person': {
            'note': 'Run each as the signed-in person (Tenant Atlas live tools), following next_cursor until it is null, '
                    'and save every page: python3 health/capture.py put <store> tenant_soap_get <args.json> '
                    '<response.json> --purpose psa-025',
            'calls': [{'tool': 'tenant_soap_get', 'args': soap_args(s)} for s in SOAP]},
        'capture_request': {
            'note': 'PSA-025: the PSA load reports, read only. Add "connection" and "pin" to read through the broker '
                    'with a read-only service-account connection. Rows stay in the private store.',
            'items': items},
    }


# ------------------------------------------------------------------ normalise

def soap_value(v):
    """mcp/live.js xmlToJson -> payload shape: IDs as {"type", "value"} lists, attributes dropped."""
    if isinstance(v, list):
        return [soap_value(x) for x in v]
    if not isinstance(v, dict):
        return v
    keys = [k for k in v if not k.startswith('@')]
    if keys == ['#text']:
        return v['#text']
    out = {}
    for k in keys:
        if k == '#text':
            continue
        if k == 'ID':
            ids = v['ID'] if isinstance(v['ID'], list) else [v['ID']]
            out['ID'] = [{'type': t, 'value': val} for i in ids if isinstance(i, dict) for t, val in i.items()]
        else:
            out[k] = soap_value(v[k])
    return out


def raas_value(v):
    """RaaS JSON -> payload shape: a reference {"id": WID, "descriptor": ...} becomes {"ID": [WID]}."""
    if isinstance(v, list):
        return [raas_value(x) for x in v]
    if isinstance(v, dict):
        if WID.fullmatch(str(v.get('id', ''))) and set(v) <= {'id', 'descriptor', 'href'}:
            return {'ID': [{'type': 'WID', 'value': v['id']}]}
        return {k: raas_value(x) for k, x in v.items()}
    return v


def canon(rows: list) -> list:
    """One order whatever order or paging Workday used, so the same rows always give the same file."""
    return sorted(rows, key=lambda r: json.dumps(r, sort_keys=True, ensure_ascii=False))


# ------------------------------------------------------------------ the store

def calls(store: Path):
    for p in sorted(glob.glob(str(store / 'calls' / '*.json'))):
        with open(p) as f:
            yield json.load(f)


def _ts(v: str) -> dt.datetime:
    return dt.datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)


def _window(pages: list, what: str, hours: float) -> tuple[str, str]:
    """Every page of one source must come from one sitting. put keeps a re-saved page's first captured_at and the
    latest save in last_captured_at, so both count: pages from two recordings cannot mix silently."""
    try:
        times = sorted(_ts(t) for c in pages for t in {c['captured_at'], c.get('last_captured_at') or c['captured_at']})
    except (KeyError, TypeError, ValueError):
        raise RecordError(f'{what}: a page has no readable captured_at')
    if times[-1] - times[0] > dt.timedelta(hours=hours):
        raise RecordError(f'{what}: pages were captured more than {hours:g} hours apart; record the query again in one go')
    f = '%Y-%m-%dT%H:%M:%SZ'
    return times[0].strftime(f), times[-1].strftime(f)


def _chain(pages: list, what: str) -> list:
    """The pages in order, from the page asked without a cursor through each next_cursor to the page that has none.
    A page re-saved with different rows, a page off the chain, a loop or a missing link stops the run."""
    if any(c.get('recaptured_differs') for c in pages):
        raise RecordError(f'{what}: a page was saved again with different rows (recaptured_differs); '
                          'record the whole query again into an empty store')
    by_cursor = {}
    for c in pages:
        cur = c['args'].get('cursor') or None
        if cur in by_cursor:
            raise RecordError(f'{what}: two pages recorded for the same cursor')
        by_cursor[cur] = c
    if None not in by_cursor:
        raise RecordError(f'{what}: the first page (asked without a cursor) is missing')
    out, cur, seen = [], None, set()
    while True:
        if cur in seen:
            raise RecordError(f'{what}: the pages loop')
        seen.add(cur)
        page = by_cursor.get(cur)
        if page is None:
            raise RecordError(f'{what}: a page in the middle is missing (the last page is missing or cut off)')
        out.append(page)
        cur = page.get('next_cursor') or None
        if cur is None:
            break
    if len(out) != len(pages):
        raise RecordError(f'{what}: {len(pages) - len(out)} recorded page(s) are not on the chain from the first page '
                          '(another recording mixed in); record the query again into an empty store')
    return out


def soap_rows(store: Path, s: dict, hours: float = 6) -> tuple[list, dict]:
    """Every row of one SOAP query from its recorded pages, or RecordError when a page is missing, cut or mixed in."""
    want = {k: v for k, v in soap_args(s).items() if k != 'count'}
    pages = [c for c in calls(store) if c.get('tool') == 'tenant_soap_get'
             and {k: v for k, v in c['args'].items() if k not in ('count', 'cursor', 'version', 'limit')} == want]
    if not pages:
        raise RecordError(f"{s['operation']}: no recorded page (run the plan's call and save it with put)")
    if len({(c['args'].get('count'), c['args'].get('version')) for c in pages}) != 1:
        raise RecordError(f"{s['operation']}: pages recorded with different count or version; keep one recording")
    pages = _chain(pages, s['operation'])
    first, last = _window(pages, s['operation'], hours)
    rows = [r for c in pages for r in c['rows']]
    if any(not isinstance(r, dict) or not r for r in rows):
        raise RecordError(f"{s['operation']}: a row was cut to fit the live page; record it with a smaller count")
    total = {c.get('total') for c in pages}
    if len(total) != 1 or None in total or len(rows) != total.pop():
        raise RecordError(f"{s['operation']}: {len(rows)} rows recorded but Workday has a different total")
    used = {'tool': 'tenant_soap_get', 'operation': f"{s['service']}.{s['operation']}",
            'calls': [c['key'] for c in pages], 'captured_from': first, 'captured_at': last}
    return [soap_value(r) for r in rows], used


def _bulk_runs(store: Path, run: str | None) -> list:
    if run:
        if not re.fullmatch(r'[0-9A-Za-z_-]{1,40}', run):
            raise RecordError('--bulk-run must be a run id')
        runs = [run]
    else:
        runs = sorted(os.listdir(store / 'bulk')) if (store / 'bulk').is_dir() else []
    out = []
    for rn in runs:
        mf = store / 'bulk' / rn / 'manifest.json'
        if mf.is_file():
            items = {str(it.get('report', '')).split('/')[-1]: it for it in json.loads(mf.read_text()).get('items', [])
                     if it.get('kind') == 'raas'}
            mine = {r['report']: items[r['report']] for r in RAAS if r['report'] in items}
            if mine:
                out.append((max(str(it.get('captured_at', '')) for it in mine.values()), rn, mine))
        elif run:
            raise RecordError(f'bulk run {run}: no manifest in the store')
    return sorted(out)


def _bulk_report(store: Path, rn: str, r: dict, it: dict) -> tuple[list, dict, dict]:
    rows = []
    for part in it['parts']:
        blob = gzip.open(store / 'bulk' / rn / part['file']).read()
        if hashlib.sha256(blob).hexdigest() != part['sha256']:
            raise RecordError(f"{r['report']}: bulk part {part['file']} differs from its manifest")
        got = [json.loads(line) for line in blob.decode().splitlines() if line]
        if len(got) != part['row_count'] or (part.get('total') is not None and part['total'] != len(got)):
            raise RecordError(f"{r['report']}: bulk part {part['file']} is incomplete")
        rows += got
    used = {'route': 'capture/bulk.py', 'bulk_run': rn, 'captured_at': it.get('captured_at')}
    return [raas_value(x) for x in rows], dict(it.get('params') or {}), used


def _person_report(store: Path, r: dict, hours: float) -> tuple[list, dict, dict]:
    recs = [c for c in calls(store) if c.get('tool') == 'tenant_run_report' and c['args'].get('report') == r['report']]
    if not recs:
        raise RecordError(f"{r['report']}: no bulk capture or recorded call (push the plan's capture request)")
    groups = {json.dumps(c['args'].get('params') or {}, sort_keys=True) for c in recs}
    if len(groups) != 1:
        raise RecordError(f"{r['report']}: recorded with different prompts; keep one recording")
    if len({(c['args'].get('limit'), c['args'].get('count')) for c in recs}) != 1:
        raise RecordError(f"{r['report']}: pages recorded with different page sizes; keep one recording")
    recs = _chain(recs, r['report'])
    first, last = _window(recs, r['report'], hours)
    rows = [x for c in recs for x in c['rows']]
    if any(not isinstance(x, dict) or not x for x in rows) or {c.get('total') for c in recs} != {len(rows)}:
        raise RecordError(f"{r['report']}: the recorded pages do not add up to the report's total")
    used = {'tool': 'tenant_run_report', 'calls': [c['key'] for c in recs], 'captured_from': first, 'captured_at': last}
    return [raas_value(x) for x in rows], json.loads(groups.pop()), used


def raas_all(store: Path, bulk_run: str | None, hours: float = 6) -> dict:
    """The three reports from ONE capture: one bulk run holding all three complete, or (with no bulk capture of them
    at all) the signed-in person's recorded calls. A newer bulk run that holds a PSA report not complete is never
    skipped in silence: the run stops and names it (pick a run with --bulk-run). The three must be asked with the
    same company and end date, so time, billable transactions and invoices describe the same slice."""
    runs = _bulk_runs(store, bulk_run)
    got = {}
    if runs:
        complete = [x for x in runs if len(x[2]) == len(RAAS) and all(it.get('status') == 'ok' for it in x[2].values())]
        if not complete:
            raise RecordError(f'bulk run {runs[-1][1]}: does not hold all three PSA reports complete '
                              f'({", ".join(sorted(k + "=" + str(v.get("status")) for k, v in runs[-1][2].items()))})')
        chosen = complete[-1]
        newer = [x for x in runs if x > chosen]
        if newer and not bulk_run:
            raise RecordError(f'bulk run {newer[-1][1]} is newer than {chosen[1]} but does not hold all three PSA '
                              f'reports complete; pass --bulk-run to choose a run')
        for r in RAAS:
            got[r['file']] = _bulk_report(store, chosen[1], r, chosen[2][r['report']])
    else:
        for r in RAAS:
            got[r['file']] = _person_report(store, r, hours)
    # company and end date must agree (billable transactions may look back further: it asks by last update)
    asked = {}
    for r in RAAS:
        prompts = got[r['file']][1]
        asked[r['file']] = (str(prompts.get(r['prompts'][0])), str(prompts.get(r['prompts'][2])))
    if len(set(asked.values())) != 1 or any(v == 'None' for pair in asked.values() for v in pair):
        raise RecordError('the three PSA reports were asked for different companies or end dates: '
                          + '; '.join(f'{f}: {v[0]} to {v[1]}' for f, v in sorted(asked.items())))
    return got


# ------------------------------------------------------------------ assemble

# Recorded payloads are tenant data: they may only be written under the private store. PSA_RECORD_ROOT adds a root
# (tests use a temporary folder); it never allows a path inside a repository.
PRIVATE_ROOTS = ['/mnt/project-files']
# who ran a recording: one of these roles, never a personal name (a lower-case name would pass any pattern)
ROLES = ('psa lead', 'project owner', 'migration operator', 'finance controller', 'test')
ROLE = re.compile('|'.join(re.escape(r) for r in ROLES))


def private_roots() -> list[Path]:
    roots = [Path(p) for p in PRIVATE_ROOTS]
    extra = os.environ.get('PSA_RECORD_ROOT')
    if extra:
        x = Path(extra).resolve()
        home = Path.home().resolve()
        # a filesystem root, the home folder or anything above it would allow almost every path
        if x == Path(x.anchor) or x == home or x in home.parents:
            raise RecordError(f'PSA_RECORD_ROOT {extra} is too wide: name one private folder')
        roots.append(x)
    return [p.resolve() for p in roots if p.exists()]


def in_a_repository(path: Path) -> bool:
    p = path.resolve()
    if p == ROOT or ROOT in p.parents:
        return True
    return any((q / '.git').exists() for q in [p, *p.parents])


def in_private_store(path: Path) -> bool:
    p = path.resolve()
    return not in_a_repository(p) and any(p == r or r in p.parents for r in private_roots())


class no_network:
    """Switches the network off while the recorder runs, and back on after (so importing code is not left without)."""
    NAMES = ('socket', 'create_connection', 'getaddrinfo')

    def __enter__(self):
        def refuse(*a, **k):
            raise OSError('network disabled: the recorder reads the store only')
        self.saved = {n: getattr(socket, n) for n in self.NAMES}
        for n in self.NAMES:
            setattr(socket, n, refuse)
        return self

    def __exit__(self, *exc):
        for n, v in self.saved.items():
            setattr(socket, n, v)
        return False


def _write(path: Path, blob: bytes, append: bool = False):
    """Write without following a link someone left at the target."""
    flags = os.O_WRONLY | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | (os.O_APPEND if append else os.O_TRUNC)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as e:
        raise RecordError(f'cannot write {path.name}: {e.strerror} (a link at the target is refused)')
    with os.fdopen(fd, 'wb') as f:
        f.write(blob)


def _now(now):
    return now or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _log(store: Path, entry: dict):
    _write(store / 'psa_recordings.jsonl', (json.dumps(entry, sort_keys=True) + '\n').encode(), append=True)


def assemble(store: Path, out: Path, run_by: str, bulk_run: str | None = None, now: str | None = None,
             hours: float = 6) -> dict:
    if not in_private_store(out) or not in_private_store(store):
        raise RecordError('recorded payloads are tenant data: store and --out must be in the private store '
                          f'({", ".join(PRIVATE_ROOTS)}), never in a repository')
    with no_network():
        try:
            if not ROLE.fullmatch(run_by or ''):
                raise RecordError('--run-by names who ran the recording as one of the roles '
                                  f'({", ".join(ROLES)}), never a personal name')
            try:
                return _assemble(store, out, run_by, bulk_run, now, hours)
            except RecordError:
                raise
            except (KeyError, IndexError, TypeError, ValueError, OSError, EOFError, zlib.error) as e:
                # a malformed store is a refused run like any other: logged, and no traceback with store values
                raise RecordError(f'the store is malformed or incomplete ({type(e).__name__}); '
                                  'record the queries again into an empty store') from None
        except RecordError as e:
            # a refused run is logged too (the reason names sources, never row values)
            _log(store, {'recorded_at': _now(now), 'status': 'refused', 'reason': str(e),
                         'run_by': run_by if ROLE.fullmatch(run_by or '') else None, 'out': str(out)})
            raise


def _assemble(store, out, run_by, bulk_run, now, hours) -> dict:
    docs, sources = {}, {}
    for s in SOAP:
        rows, used = soap_rows(store, s, hours)
        docs[s['file']] = {'operation': f"{s['service']}.{s['operation']}", 'request': s['request'],
                           'pages': [{'Response_Data': {s['element']: canon(rows)}}]}
        sources[s['file']] = used
    for f, (rows, prompts, used) in raas_all(store, bulk_run, hours).items():
        r = next(x for x in RAAS if x['file'] == f)
        docs[f] = {'report': r['report'], 'prompts': prompts, 'Report_Entry': canon(rows)}
        sources[f] = used
    # one sitting across ALL sources: the SOAP pages and the three reports describe the same moment, within the window
    stamps = []
    for f, used in sources.items():
        got = [used.get(k) for k in ('captured_from', 'captured_at') if used.get(k)]
        if not got:
            raise RecordError(f'{f}: its capture has no captured_at')
        stamps += got
    try:
        times = sorted(_ts(t) for t in stamps)
    except (TypeError, ValueError):
        raise RecordError('a capture has no readable captured_at')
    if times[-1] - times[0] > dt.timedelta(hours=hours):
        raise RecordError(f'the SOAP pages and the reports were captured more than {hours:g} hours apart; '
                          'record them in one sitting (or raise --window-hours knowingly)')
    out.mkdir(parents=True, exist_ok=True)
    if out.is_symlink() or not in_private_store(out):
        raise RecordError('--out resolved outside the private store')
    files = {}
    for f, d in sorted(docs.items()):
        blob = (json.dumps(d, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode()
        _write(out / f, blob)
        n = len(d['Report_Entry']) if 'Report_Entry' in d else len(next(iter(d['pages'][0]['Response_Data'].values())))
        files[f] = {'sha256': hashlib.sha256(blob).hexdigest(), 'rows': n, **sources[f]}
    stamps = [v[k] for v in files.values() for k in ('captured_from', 'captured_at') if v.get(k)]
    rec = {'recorded_at': _now(now), 'status': 'ok', 'run_by': run_by, 'store': str(store), 'out': str(out),
           'read_only': 'SOAP Get_ as the signed-in person; RaaS GET via capture',
           # SOAP pages carry no As_Of_Entry_Moment (the live tool sets the response filter): the window is when the
           # reads were made, and a change in the tenant inside it can move rows between pages (README)
           'captured_window': [min(stamps), max(stamps)] if stamps else None,
           'files': files}
    _write(out / 'recording.json', (json.dumps(rec, indent=1, sort_keys=True) + '\n').encode())
    _log(store, rec)
    return rec


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('plan')
    p.add_argument('--company', required=True)
    p.add_argument('--from', dest='date_from', required=True)
    p.add_argument('--to', dest='date_to', required=True)
    p = sub.add_parser('assemble')
    p.add_argument('store')
    p.add_argument('--out', required=True)
    p.add_argument('--run-by', required=True)
    p.add_argument('--bulk-run')
    p.add_argument('--window-hours', type=float, default=6,
                   help='most hours between the first and last page of one source (default 6)')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'plan':
            print(json.dumps(plan(a.company, a.date_from, a.date_to), indent=1))
        else:
            rec = assemble(Path(a.store), Path(a.out), a.run_by, a.bulk_run, hours=a.window_hours)
            # counts and hashes only: the rows stay in the store
            print(json.dumps({f: {'rows': v['rows'], 'sha256': v['sha256']} for f, v in rec['files'].items()}, indent=1))
    except RecordError as e:
        print(f'record: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
