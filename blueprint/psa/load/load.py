"""PSA-016, PSA-024: load customers, contracts, projects, rate cards, tasks, approved time, invoices and billing from a
PSA staging run.

    python3 blueprint/psa/load/load.py --run <run dir> --out <dir> --run-by "<name>" [--apply] [psql args]

The run is what extract.py writes (or any source that writes the staging contract). Without --apply everything runs
and is counted, then rolled back. The loader:
  - validates the run (staging/validate.py: manifest, row counts, sha256, columns). A tenant run loads only as a
    login granted core_loader and psa_loader and nothing above them (PSA-023); the owner may load synthetic runs;
  - opens a load batch naming who ran it, in one transaction, and hands the whole run to psa_load_apply (PSA
    migrations 0023, 0024) as one JSON argument: the database decides the tables, columns and references a load may write,
    under an advisory lock, so the login needs no table rights;
  - matches every row on its Workday id in external_ref (system workday; objects customer, customer_contract,
    customer_contract_line, project, rate_sheet, rate_sheet_line, project_task, time_block, customer_invoice,
    customer_invoice_line, billing_line, invoice_application), so a second run updates in place and never
    duplicates; a new row takes the id the extract gave it and gets its external_ref row. A billing line for time
    PSA billed already is matched to PSA's own billable row for that time block (PSA-024), never inserted again;
  - turns every reference into the target's id through external_ref: the run's own rows, or company, worker (a
    person; a time block's worker is that person's primary employment), employment, project_task, project_role
    already in the target. A reference it cannot find rejects the row, and rows that need a rejected row fall out
    the same way, in load order: customer party, customer account, contract, project, rate sheet and lines, task,
    contract line, time, invoice and lines, billing line, invoice application (a contract or project needs its
    customer's account, so a rejected account rejects them); a Workday id whose
    target row was removed is rejected, never reported unchanged;
  - writes only the columns the source map fills, keeps keys the application added to attributes, and lists every
    insert, update and new Workday id in load_batch_row. Approved time loads as source 'import' and is billed and
    priced by the usual trigger from the rate sheets loaded before it; approved time Workday later changes is
    rejected, as the database refuses it (a correction is a new entry). A billing line whose quantity or amount
    differs from PSA's priced row, or whose status would move other than to invoiced, is rejected;
  - writes <out>/rejects.csv (table, staging key, Workday id, reason; values in database messages are masked) and
    <out>/load_report.json (counts per table and outcome). Nothing is dropped silently.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from staging.validate import validate  # noqa: E402

SOURCE_MAP = ROOT / 'blueprint/psa/source_map/source_map.csv'

# table -> (qualified name, key column, own Workday object, {reference column: object}, rule columns, insert-only).
# The database's psa_load_config() (PSA migration 0023) is what a load obeys; test_psa_load.py checks the two agree.
TABLES = {
    'party': ('party', 'id', 'customer', {}, ['party_number', 'name', 'status'], ['id', 'roles']),
    'customer_account': ('psa.customer_account', 'party_id', None, {'party_id': 'customer'}, ['attributes'], []),
    'customer_contract': ('psa.customer_contract', 'id', 'customer_contract',
                          {'company_id': 'company', 'customer_id': 'customer_account', 'bill_to_customer_id': 'customer_account'},
                          ['status', 'attributes'], ['id']),
    'project': ('psa.project', 'id', 'project',
                {'company_id': 'company', 'customer_id': 'customer_account', 'manager_person_id': 'worker'}, ['attributes'], ['id']),
    'rate_card': ('psa.rate_card', 'id', 'rate_sheet', {}, ['attributes'], ['id']),
    'rate_card_line': ('psa.rate_card_line', 'id', 'rate_sheet_line',
                       {'rate_card_id': 'rate_sheet', 'project_role_id': 'project_role', 'employment_id': 'employment',
                        'service_item_id': 'service_item'}, [], ['id']),
    'project_task': ('psa.project_task', 'id', 'project_task', {'project_id': 'project'}, ['attributes'], ['id']),
    'contract_line': ('psa.contract_line', 'id', 'customer_contract_line',
                      {'contract_id': 'customer_contract', 'project_id': 'project', 'service_item_id': 'service_item',
                       'rate_card_id': 'rate_sheet'}, ['attributes'], ['id']),
    'time_entry': ('psa.time_entry', 'id', 'time_block',
                   {'employment_id': 'employment', 'project_id': 'project', 'task_id': 'project_task',
                    'project_role_id': 'project_role'}, ['source', 'attributes'], ['id']),
    'invoice': ('psa.invoice', 'id', 'customer_invoice', {'company_id': 'company', 'customer_id': 'customer'},
                ['attributes'], ['id']),
    'invoice_line': ('psa.invoice_line', 'id', 'customer_invoice_line',
                     {'invoice_id': 'customer_invoice', 'contract_line_id': 'customer_contract_line', 'project_id': 'project',
                      'task_id': 'project_task', 'service_item_id': 'service_item'}, [], ['id']),
    'billable_transaction': ('psa.billable_transaction', 'id', 'billing_line',
                             {'project_transaction_id': 'time_block_cost', 'contract_line_id': 'customer_contract_line',
                              'project_id': 'project', 'employment_id': 'employment',
                              'invoice_line_id': 'customer_invoice_line'}, [], ['id']),
    'invoice_line_source': ('psa.invoice_line_source', 'id', 'invoice_application',
                            {'invoice_line_id': 'customer_invoice_line', 'billable_transaction_id': 'billing_line'}, [], ['id']),
}
# Load order (PSA migration 0024): rates before contract lines and time, so time is priced as it is billed; invoices
# and their lines before the billing lines that name them.
ORDER = ['party', 'customer_account', 'customer_contract', 'project', 'rate_card', 'rate_card_line', 'project_task',
         'contract_line', 'time_entry', 'invoice', 'invoice_line', 'billable_transaction', 'invoice_line_source']
AREA = {'party': 'core'}


def mapped_columns(table: str) -> list[str]:
    """The columns a load writes: the ones the source map fills from Workday, plus the rule columns."""
    qual, key, own, refs, rules, _ = TABLES[table]
    cols = []
    if table != 'party':
        with open(SOURCE_MAP, newline='') as f:
            cols = [r['column'] for r in csv.DictReader(f)
                    if r['table'] == table and r['source_type'] in ('wws', 'raas') and r['column'] != key]
    return cols + [c for c in rules if c not in cols]


def text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if hasattr(v, 'isoformat'):
        return v.isoformat()
    s = str(v)
    return s if s != '' else None


def sql_literal(v: str) -> str:
    """A standard SQL string literal (standard_conforming_strings is on: only the quote is doubled)."""
    if '\x00' in v:
        raise ValueError('a staged value holds a NUL character')
    return "'" + v.replace("'", "''") + "'"


def build_script(run: Path, manifest: dict, apply: bool) -> str:
    """The psql script: open a batch, load the run with psa_load_apply (PSA-023), close the batch, commit or roll
    back. The tables, columns and references are the database's constant (psa_load_config), not this script's."""
    import pyarrow.parquet as pq
    lines = [r'\set ON_ERROR_STOP 1', r'\pset tuples_only on', r'\pset format unaligned', 'set standard_conforming_strings = on;', 'begin;',
             'set local search_path = psa, public, pg_temp;',
             r"select core_open_load_batch(:'run_by', :'source') is not null as opened \gset"]
    staged = {}
    for t in ORDER:
        area = AREA.get(t, 'psa')
        entry = manifest['schemas'].get(area, {}).get('tables', {}).get(t)
        if entry is None:
            continue
        staged[t] = [{n: text(v) for n, v in row.items()} for row in pq.read_table(run / entry['file']).to_pylist()]
    payload = json.dumps(staged, ensure_ascii=False, separators=(',', ':'))
    lines.append(f"select 'psa-load-result ' || psa_load_apply({sql_literal(payload)}::jsonb)::text;")
    lines.append(r'select core_close_load_batch() is not null as closed \gset')
    lines.append('commit;' if apply else 'rollback;')
    return '\n'.join(lines) + '\n'


def login_kind(psql_args: list[str]) -> str:
    """psa_loader for a login that holds psa_loader and nothing above it (not a superuser, BYPASSRLS, CREATEROLE,
    pg_read_all_data or pg_write_all_data, the owner or an application login); anything else is other."""
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c',
                           """select case when r.rolsuper or r.rolbypassrls or r.rolcreaterole
                                            or pg_has_role(session_user, 'pg_write_all_data', 'member')
                                            or pg_has_role(session_user, 'pg_read_all_data', 'member')
                                            or pg_has_role(session_user, (select relowner from pg_class where oid = 'psa.project'::regclass), 'usage')
                                            or pg_has_role(session_user, 'core_app', 'member') then 'other'
                                          when pg_has_role(session_user, 'psa_loader', 'member') then 'psa_loader'
                                          else 'other' end
                              from pg_roles r where r.rolname = session_user"""],
                          check=True, capture_output=True, text=True).stdout.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--run-by', required=True, help='who runs the load (recorded on the load batch)')
    ap.add_argument('--apply', action='store_true', help='commit; without it the load runs and is rolled back')
    a, psql_args = ap.parse_known_args(argv)
    manifest = validate(a.run)
    sources = {s['source'] for s in manifest['schemas'].values()}
    if not all(s.startswith('synthetic:') for s in sources) and login_kind(psql_args) != 'psa_loader':
        sys.exit('refused: this run is not synthetic, and tenant data loads only as a login granted core_loader and '
                 'psa_loader and nothing above them (PSA-023). The owner may load synthetic runs only.')
    if not re.fullmatch(r'[^\x00-\x1f]{1,200}', a.run_by):
        sys.exit('--run-by: 1 to 200 printable characters')
    a.out.mkdir(parents=True, exist_ok=True)
    script = build_script(a.run, manifest, a.apply)
    res = subprocess.run(['psql', '-X', '-q', *psql_args, '-v', f'run_by={a.run_by}',
                          '-v', f"source=psa-load {manifest['run_id']} {','.join(sorted(sources))}"],
                         input=script, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(res.stderr)
        return 2
    result = json.loads(next(x for x in res.stdout.splitlines() if x.startswith('psa-load-result '))[16:])
    rows = result['rows']
    with (a.out / 'rejects.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['table', 'staging_key', 'workday_id', 'reason'])
        for r in rows:
            if r['outcome'] == 'rejected':
                w.writerow([r['tbl'], r['row_key'], r['workday_id'], r['reason']])
    counts: dict = {}
    for r in rows:
        counts.setdefault(r['tbl'], {}).setdefault(r['outcome'], 0)
        counts[r['tbl']][r['outcome']] += 1
    report = {'run_id': manifest['run_id'], 'as_of': manifest['as_of'], 'applied': a.apply, 'load_batch': result['batch'],
              'tables': counts, 'rejected': sum(1 for r in rows if r['outcome'] == 'rejected')}
    (a.out / 'load_report.json').write_text(json.dumps(report, indent=1, sort_keys=True) + '\n')
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
