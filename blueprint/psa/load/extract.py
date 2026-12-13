"""PSA-016, PSA-024: turn recorded Workday responses into a PSA staging run, driven by the PSA-015 source map.

    python3 blueprint/psa/load/extract.py --payloads <dir> --out <run dir> --run-id <id> [--as-of YYYY-MM-DD]

<dir> holds one recorded response per source: Get_Customers.json, Get_Customer_Contracts.json, Get_Projects.json,
Get_Contract_Rate_Sheets.json, Get_Project_Plans.json, Get_Customer_Invoices.json (SOAP responses as JSON,
{"operation", "request", "pages": [{"Response_Data": ...}]}) and the RaaS reports PSA_Project_Time.json,
PSA_Billable_Transactions.json and PSA_Invoice_Proposals.json ({"report", "prompts", "Report_Entry": [...]}). A reference is {"ID": [{"type": "WID", "value": ...},
...]}. Each column's Workday field comes from blueprint/psa/source_map/source_map.csv (wws rows by field_path, raas
rows by report field); the integration engine writes each table (engine/ie/target_table.py write_staging, the same
writer every migration extract uses), so the run is a normal staging run (staging/README.md) the loader validates.

Rules on top of the source map, all here so a reviewer sees them in one place:
  - A row's id is its own Workday id (WID, printed as a uuid); a contract or rate sheet line has no reference of its
    own, so its id is a uuid5 of its parent's WID and line number, and an invoice application (invoice line to
    billable transaction) a uuid5 of the two WIDs. A reference column holds the referenced WID; the loader turns
    it into the target's id through external_ref, never trusting it as an id.
  - Each row keeps its Workday id and the payload record it came from in attributes (workday_id, workday_record:
    file, row element and Workday id, never a position, so a reordered or re-paged pull changes nothing),
    and the run's payloads.json lists every payload file with its sha256, so every loaded row traces back.
  - Text read from a reference is its first non-WID ID, decoded through values.csv where the column has entries there.
  - Customers become core party rows (Finance owns party; the PSA source map does not cover it): party_number from
    Customer_ID, name from Customer_Name, the customer role, status decoded.
  - Contracts are requested with Contract_Status = Approved, so they load as approved; any other request loads them
    as draft (the database default the source map names).
  - Time loads only once Workday has approved it: other statuses are left out and counted (not_approved_in_workday),
    and load in the weekly run after Workday approves them. Loaded time is source 'import'.
  - A NOT NULL column with nothing from Workday takes the default the source map names; load-time stamps are as-of.
Nothing is read from a tenant here: record.py (PSA-025) assembles these files from reads recorded in the private store
(see README.md), and a run built from tenant data stays under /mnt/project-files/ (SEC-003).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import re
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / 'engine'))
from ie import target_table as tt  # noqa: E402

SOURCE_MAP = ROOT / 'blueprint/psa/source_map/source_map.csv'
VALUES = HERE / 'values.csv'
LINE_NS = uuid.UUID('6f1c2a4e-3d5b-4c7a-9e8f-1a2b3c4d5e6f')   # contract line ids: uuid5(LINE_NS, "<contract WID>/<line>")

# (area, table, payload file, row element, own id) in load order. The row element is where one row's fields start.
# The own id is a reference element of the row (its WID); ('raas', field): a report field holding the WID;
# ('line', parent element, parent reference, number field): a line with no reference of its own, named by its parent's
# WID and line number; ('pair', field, field): a report row named by the two WIDs it joins.
RL = '/Response_Data/Contract_Rate_Sheet/Contract_Rate_Sheet_Data/Rate_Sheet_Line_Data'
SCOPE = [
    ('core', 'party', 'Get_Customers.json', '/Response_Data/Customer', 'Customer_Reference'),
    ('psa', 'customer_account', 'Get_Customers.json', '/Response_Data/Customer', 'Customer_Reference'),
    ('psa', 'customer_contract', 'Get_Customer_Contracts.json', '/Response_Data/Customer_Contract', 'Customer_Contract_Reference'),
    ('psa', 'project', 'Get_Projects.json', '/Response_Data/Project', 'Project_Reference'),
    ('psa', 'rate_card', 'Get_Contract_Rate_Sheets.json', '/Response_Data/Contract_Rate_Sheet', 'Contract_Rate_Sheet_Reference'),
    ('psa', 'rate_card_line', 'Get_Contract_Rate_Sheets.json', RL,
     ('line', '/Response_Data/Contract_Rate_Sheet', 'Contract_Rate_Sheet_Reference', 'Line_Number')),
    ('psa', 'project_task', 'Get_Project_Plans.json',
     '/Response_Data/Project_Plan/Project_Plan_Data/Project_Plan_Phase_Data/Project_Plan_Task_Data', 'Project_Plan_Task_Reference'),
    ('psa', 'contract_line', 'Get_Customer_Contracts.json',
     '/Response_Data/Customer_Contract/Customer_Contract_Data/Customer_Contract_Line_Replacement_Data',
     ('line', '/Response_Data/Customer_Contract', 'Customer_Contract_Reference', 'Line_Number')),
    ('psa', 'time_entry', 'PSA_Project_Time.json', 'Report_Entry', ('raas', 'Time_Block_ID')),
    ('psa', 'invoice', 'Get_Customer_Invoices.json', '/Response_Data/Customer_Invoice', 'Customer_Invoice_Reference'),
    ('psa', 'invoice_line', 'Get_Customer_Invoices.json',
     '/Response_Data/Customer_Invoice/Customer_Invoice_Data/Customer_Invoice_Line_Replacement_Data', 'Customer_Invoice_Line_Reference'),
    ('psa', 'billable_transaction', 'PSA_Billable_Transactions.json', 'Report_Entry', ('raas', 'Billable_Transaction_ID')),
    ('psa', 'invoice_line_source', 'PSA_Invoice_Proposals.json', 'Report_Entry',
     ('pair', 'Customer_Invoice_Line', 'Billable_Transaction')),
]
PARTY = {'party_number': '/Response_Data/Customer/Customer_Data/Customer_ID',
         'name': '/Response_Data/Customer/Customer_Data/Customer_Name',
         'status': '/Response_Data/Customer/Customer_Data/Customer_Status_Data/Customer_Status_Value_Reference'}
DEFAULT = re.compile(r"database default \('?([^')]*)'?\)")
WID = re.compile(r'[0-9a-f]{32}')


def source_map() -> dict:
    out: dict = {}
    with open(SOURCE_MAP, newline='') as f:
        for r in csv.DictReader(f):
            out.setdefault(r['table'], {})[r['column']] = r
    return out


def values() -> dict:
    out: dict = {}
    with open(VALUES, newline='') as f:
        for r in csv.DictReader(f):
            out[(r['table'], r['column'], r['workday'])] = r['value']
    return out


def is_ref(node) -> bool:
    return isinstance(node, dict) and isinstance(node.get('ID'), list)


def ref_wid(node) -> str | None:
    for i in node.get('ID', []):
        if i.get('type') == 'WID' and WID.fullmatch(str(i.get('value', ''))):
            return i['value']
    return None


def ref_text(node) -> str | None:
    return next((str(i['value']) for i in node.get('ID', []) if i.get('type') != 'WID'), None)


def elements(doc, path: str):
    """(element, locator) for every element at an absolute path, walking repeated elements (lists) in order."""
    segs = path.strip('/').split('/')
    found = [(doc, '')]
    for s in segs:
        nxt = []
        for node, loc in found:
            v = node.get(s) if isinstance(node, dict) else None
            if isinstance(v, list):
                nxt += [(x, f'{loc}/{s}[{i}]') for i, x in enumerate(v)]
            elif v is not None:
                nxt.append((v, f'{loc}/{s}'))
        found = nxt
    return found


def at(node, rel: str):
    """The first value at a path relative to node (repeated elements take their first item)."""
    for s in [x for x in rel.strip('/').split('/') if x]:
        if isinstance(node, list):
            node = node[0] if node else None
        node = node.get(s) if isinstance(node, dict) else None
        if node is None:
            return None
    return node[0] if isinstance(node, list) and node else node


def rows_of(doc, row_path: str):
    """(row element, ancestors {path: element}, locator) for each row; SOAP payloads are paged."""
    if row_path == 'Report_Entry':
        for i, e in enumerate(doc.get('Report_Entry', [])):
            yield e, {}, f'Report_Entry[{i}]'
        return
    for pi, page in enumerate(doc.get('pages', [])):
        segs = row_path.strip('/').split('/')
        # walk level by level so each row knows the ancestor elements (a line knows its contract)
        level = [(page, {}, f'pages[{pi}]')]
        for depth, s in enumerate(segs):
            nxt = []
            for node, anc, loc in level:
                v = node.get(s) if isinstance(node, dict) else None
                items = v if isinstance(v, list) else ([v] if v is not None else [])
                for i, x in enumerate(items):
                    p = '/' + '/'.join(segs[:depth + 1])
                    nxt.append((x, {**anc, p: x}, f'{loc}/{s}[{i}]' if isinstance(v, list) else f'{loc}/{s}'))
            level = nxt
        yield from level


def value_at(row, anc: dict, row_path: str, field_path: str):
    if row_path == 'Report_Entry':
        return row.get(field_path)
    if field_path.startswith(row_path + '/'):
        return at(row, field_path[len(row_path):])
    for p in sorted(anc, key=len, reverse=True):     # a field of an ancestor (a line's contract reference)
        if field_path.startswith(p + '/'):
            return at(anc[p], field_path[len(p):])
    return None


def cell(v, udt: str, table: str, column: str, decode: dict) -> str:
    if v is None:
        return ''
    if is_ref(v):
        if udt == 'uuid':
            return ref_wid(v) or ''
        v = ref_text(v)
        if v is None:
            return ''
    v = str(v)
    return decode.get((table, column, v), v)


def wid_of(v) -> str:
    """A WID from a reference or a report field holding one."""
    return (ref_wid(v) or '') if is_ref(v) else str(v or '')


def own_wid(row, anc: dict, own) -> str:
    """A row's own Workday id, by the SCOPE rule above."""
    if isinstance(own, str):
        return ref_wid(row.get(own) or {}) or ''
    if own[0] == 'raas':
        return wid_of(row.get(own[1]))
    if own[0] == 'line':
        _, parent, parent_ref, number = own
        return f"{ref_wid(anc[parent].get(parent_ref) or {}) or ''}/{row.get(number, '')}"
    return f'{wid_of(row.get(own[1]))}/{wid_of(row.get(own[2]))}'


def record(fname: str, row_path: str, wid: str) -> str:
    """Where a row came from, by its Workday id rather than its position (Workday's order and paging move):
    <file>#<row element>[<id>], and a contract line as <contract WID>/<line number>."""
    return f'{fname}#{row_path}[{wid}]'


def find_record(payloads: Path, rec: str):
    """The payload element a workday_record names, or None (the tests check it carries that Workday id)."""
    fname, rest = rec.split('#', 1)
    row_path, wid = rest[:-1].rsplit('[', 1)
    own = next(s[4] for s in SCOPE if s[2] == fname and s[3] == row_path)
    doc = json.loads((payloads / fname).read_text())
    for row, anc, _ in rows_of(doc, row_path):
        if own_wid(row, anc, own) == wid:
            return row
    return None


def iso_ts(as_of: str) -> str:
    return f'{as_of}T00:00:00+00:00'


def extract(payloads: Path, out: Path, run_id: str, as_of: str, synthetic: bool = False) -> dict:
    smap, decode = source_map(), values()
    docs = {f: json.loads((payloads / f).read_text()) for f in sorted({s[2] for s in SCOPE})}
    out.mkdir(parents=True, exist_ok=True)
    # payloads in this repository are made up (SEC-003 keeps tenant data out); elsewhere they are a recording unless
    # whoever runs the extract says they are synthetic (--synthetic, for edited copies of the fixture)
    if payloads.resolve().is_relative_to(ROOT):
        source = f'synthetic:{payloads.resolve().relative_to(ROOT)}'
    else:
        source = f"{'synthetic' if synthetic else 'recorded'}:{payloads.name}"
    summary = {'run_id': run_id, 'as_of': as_of, 'tables': {}, 'left_out': {}}
    merged: dict = {}
    for area, table, fname, row_path, own in SCOPE:
        doc = docs[fname]
        spec = tt.spec_for(area, table)
        fields = [f['id'] for f in spec['records'][0]['fields']]
        cols = {c['name']: c for c in tt.table_columns(area, table)}
        lines, left = [], 0
        for row, anc, loc in rows_of(doc, row_path):
            r = {}
            for fid in fields:
                col = fid.split('__', 1)[0]
                c = cols.get(col)
                udt = c['udt'] if c else 'text'
                if area == 'core':
                    v = value_at(row, anc, row_path, PARTY[fid]) if fid in PARTY else None
                    r[fid] = cell(v, udt, table, fid, decode)
                    continue
                m = smap.get(table, {}).get(col)
                v = None
                if m and m['source_type'] == 'wws' and m['field_path']:
                    v = value_at(row, anc, row_path, m['field_path'])
                elif m and m['source_type'] == 'raas' and m['field_path']:
                    v = row.get(m['field_path'])
                r[fid] = cell(v, udt, table, col, decode)
            wid = own_wid(row, anc, own)   # the row's own Workday id
            key = 'party_id' if table == 'customer_account' else 'id'
            r[key] = tt.uuid_text(wid) if WID.fullmatch(wid) else (str(uuid.uuid5(LINE_NS, wid)) if '/' in wid else '')
            if 'attributes__workday_id' in r:
                r['attributes__workday_id'] = wid
                r['attributes__workday_record'] = record(fname, row_path, wid)
            if table == 'party':
                r['roles'] = 'customer'
                r['valid_during_from'] = as_of
            if table == 'customer_contract':
                r['status'] = 'approved' if doc.get('request', {}).get('Contract_Status_Reference') == 'Approved' else 'draft'
            if table == 'time_entry':
                if r['status'] not in ('approved', 'billed'):
                    left += 1
                    continue
                r['source'] = 'import'
            # NOT NULL columns Workday left empty: the default the source map names; load-time stamps are the as-of
            for fid in fields:
                c = cols.get(fid)
                if r[fid] != '' or c is None or c['nullable']:
                    continue
                if fid in ('created_at', 'updated_at'):
                    r[fid] = iso_ts(as_of)
                else:
                    d = DEFAULT.match((smap.get(table, {}).get(fid) or {}).get('default_or_step', ''))
                    if d:
                        r[fid] = d.group(1)
            buf = io.StringIO()
            csv.writer(buf, lineterminator='\n').writerow([r[f] for f in fields])
            lines.append(buf.getvalue())
        tmp = out / '.tables' / table
        m, rejected = tt.write_staging(spec, ''.join(lines), str(tmp), run_id, as_of, source)
        entry = m['schemas'][area]['tables'][table]
        (out / area).mkdir(parents=True, exist_ok=True)
        (tmp / entry['file']).replace(out / entry['file'])
        merged.setdefault(area, {})[table] = entry
        summary['tables'][f'{area}.{table}'] = {'rows': entry['rows'], 'not_staged': rejected}
        if left:
            summary['left_out'][f'{area}.{table}'] = {'not_approved_in_workday': left}
    wr = tt._writer()
    manifest = {'contract_version': wr.CONTRACT_VERSION, 'run_id': run_id, 'as_of': as_of,
                'schemas': {a: {'source': source, 'schema_hash': wr.schema_hash(t), 'tables': t} for a, t in merged.items()}}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    (out / 'payloads.json').write_text(json.dumps(
        {f: {'sha256': hashlib.sha256((payloads / f).read_bytes()).hexdigest(),
             'operation': d.get('operation') or d.get('report')} for f, d in docs.items()}, indent=1, sort_keys=True) + '\n')
    (out / 'extract_summary.json').write_text(json.dumps(summary, indent=1, sort_keys=True) + '\n')
    import shutil
    shutil.rmtree(out / '.tables', ignore_errors=True)
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--payloads', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--run-id', required=True)
    ap.add_argument('--as-of', default=dt.date.today().isoformat())
    ap.add_argument('--synthetic', action='store_true', help='the payloads are made up (an edited copy of the fixture)')
    a = ap.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', a.run_id):
        sys.exit('run id: letters, digits, dot, dash and underscore only')
    dt.date.fromisoformat(a.as_of)
    s = extract(a.payloads.resolve(), a.out, a.run_id, a.as_of, a.synthetic)
    print(json.dumps(s, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
