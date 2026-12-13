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
off while it runs), checks every query is complete, turns the recorded shapes into the payload files extract.py reads
(one per source, {"operation", "request", "pages"} or {"report", "prompts", "Report_Entry"}), and writes them, with
recording.json, to --out. --out must be in the private store, never in a repository (SEC-003). Every run appends one
line to <store>/psa_recordings.jsonl: when, who ran it (a role), the recorded calls and bulk run it used, and each
payload's sha256 and row count. No row values are printed or logged.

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


def soap_rows(store: Path, s: dict) -> tuple[list, dict]:
    """Every row of one SOAP query from its recorded pages, or RecordError when a page is missing or cut."""
    want = {k: v for k, v in soap_args(s).items() if k != 'count'}
    pages = [c for c in calls(store) if c.get('tool') == 'tenant_soap_get'
             and {k: v for k, v in c['args'].items() if k not in ('count', 'cursor', 'version', 'limit')} == want]
    if not pages:
        raise RecordError(f"{s['operation']}: no recorded page (run the plan's call and save it with put)")
    if len({(c['args'].get('count'), c['args'].get('version')) for c in pages}) != 1:
        raise RecordError(f"{s['operation']}: pages recorded with different count or version; keep one recording")
    if sum(1 for c in pages if not c.get('next_cursor')) != 1:
        raise RecordError(f"{s['operation']}: the last page is missing (or recorded twice)")
    rows = [r for c in pages for r in c['rows']]
    if any(not isinstance(r, dict) or not r for r in rows):
        raise RecordError(f"{s['operation']}: a row was cut to fit the live page; record it with a smaller count")
    total = {c.get('total') for c in pages}
    if len(total) != 1 or None in total or len(rows) != total.pop():
        raise RecordError(f"{s['operation']}: {len(rows)} rows recorded but Workday has a different total")
    used = {'tool': 'tenant_soap_get', 'operation': f"{s['service']}.{s['operation']}",
            'calls': sorted(c['key'] for c in pages), 'captured_at': max(c['captured_at'] for c in pages)}
    return [soap_value(r) for r in rows], used


def _bulk_items(store: Path, run: str | None):
    runs = [run] if run else sorted(os.listdir(store / 'bulk')) if (store / 'bulk').is_dir() else []
    for rn in runs:
        mf = store / 'bulk' / rn / 'manifest.json'
        if mf.is_file():
            for it in json.loads(mf.read_text()).get('items', []):
                yield rn, it


def raas_rows(store: Path, r: dict, bulk_run: str | None) -> tuple[list, dict, dict]:
    """A report's rows and prompts: the newest complete bulk capture, else a call recorded as the signed-in person."""
    found = [(it.get('captured_at', ''), rn, it) for rn, it in _bulk_items(store, bulk_run)
             if it.get('kind') == 'raas' and it.get('status') == 'ok' and str(it.get('report', '')).split('/')[-1] == r['report']]
    if found:
        _, rn, it = max(found, key=lambda x: (x[0], x[1]))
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
    recs = [c for c in calls(store) if c.get('tool') == 'tenant_run_report' and c['args'].get('report') == r['report']]
    if not recs:
        raise RecordError(f"{r['report']}: no bulk capture or recorded call (push the plan's capture request)")
    groups = {json.dumps(c['args'].get('params') or {}, sort_keys=True) for c in recs}
    if len(groups) != 1 or sum(1 for c in recs if not c.get('next_cursor')) != 1:
        raise RecordError(f"{r['report']}: recorded with different prompts, or the last page is missing")
    rows = [x for c in recs for x in c['rows']]
    if any(not isinstance(x, dict) or not x for x in rows) or {c.get('total') for c in recs} != {len(rows)}:
        raise RecordError(f"{r['report']}: the recorded pages do not add up to the report's total")
    used = {'tool': 'tenant_run_report', 'calls': sorted(c['key'] for c in recs),
            'captured_at': max(c['captured_at'] for c in recs)}
    return [raas_value(x) for x in rows], json.loads(groups.pop()), used


# ------------------------------------------------------------------ assemble

def in_a_repository(path: Path) -> bool:
    p = path.resolve()
    if p == ROOT or ROOT in p.parents:
        return True
    return any((q / '.git').exists() for q in [p, *p.parents])


def no_network():
    def refuse(*a, **k):
        raise OSError('network disabled: the recorder reads the store only')
    socket.socket = refuse  # type: ignore[assignment]
    socket.create_connection = refuse  # type: ignore[assignment]
    socket.getaddrinfo = refuse  # type: ignore[assignment]


def assemble(store: Path, out: Path, run_by: str, bulk_run: str | None = None, now: str | None = None) -> dict:
    if in_a_repository(out) or in_a_repository(store):
        raise RecordError('recorded payloads are tenant data: store and --out must be in the private store, not a repository')
    if not run_by.strip():
        raise RecordError('--run-by names who ran the recording (a role)')
    docs, sources = {}, {}
    for s in SOAP:
        rows, used = soap_rows(store, s)
        docs[s['file']] = {'operation': f"{s['service']}.{s['operation']}", 'request': s['request'],
                           'pages': [{'Response_Data': {s['element']: canon(rows)}}]}
        sources[s['file']] = used
    for r in RAAS:
        rows, prompts, used = raas_rows(store, r, bulk_run)
        docs[r['file']] = {'report': r['report'], 'prompts': prompts, 'Report_Entry': canon(rows)}
        sources[r['file']] = used
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for f, d in sorted(docs.items()):
        blob = (json.dumps(d, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode()
        (out / f).write_bytes(blob)
        n = len(d['Report_Entry']) if 'Report_Entry' in d else len(next(iter(d['pages'][0]['Response_Data'].values())))
        files[f] = {'sha256': hashlib.sha256(blob).hexdigest(), 'rows': n, **sources[f]}
    rec = {'recorded_at': now or dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'run_by': run_by,
           'store': str(store), 'out': str(out), 'read_only': 'SOAP Get_ as the signed-in person; RaaS GET via capture',
           'files': files}
    (out / 'recording.json').write_text(json.dumps(rec, indent=1, sort_keys=True) + '\n')
    with open(store / 'psa_recordings.jsonl', 'a') as log:
        log.write(json.dumps(rec, sort_keys=True) + '\n')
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
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'plan':
            print(json.dumps(plan(a.company, a.date_from, a.date_to), indent=1))
        else:
            no_network()
            rec = assemble(Path(a.store), Path(a.out), a.run_by, a.bulk_run)
            # counts and hashes only: the rows stay in the store
            print(json.dumps({f: {'rows': v['rows'], 'sha256': v['sha256']} for f, v in rec['files'].items()}, indent=1))
    except RecordError as e:
        print(f'record: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
