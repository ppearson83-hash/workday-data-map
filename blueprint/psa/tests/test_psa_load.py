"""PSA-016, PSA-024: load customers, contracts, projects, rate cards, tasks, approved time, invoices and billing for one
company from recorded Workday payloads, built by the integration engine from the PSA-015 source map, and reconcile it.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_psa_load.py -q
Skipped when no Postgres server answers.
"""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LOAD = ROOT / 'blueprint' / 'psa' / 'load'
PAYLOADS = LOAD / 'fixture' / 'payloads'
DB = f'psa_load_test_{os.getpid()}'
AS_OF = '2026-11-30'
sys.path.insert(0, str(ROOT))


def _module(name):
    # by file, under a unique name: other areas have their own load.py (finance payroll), and a bare
    # 'import load' would hand them this one through sys.modules in a shared pytest run
    import importlib.util
    spec = importlib.util.spec_from_file_location(f'psa_load_{name}', LOAD / f'{name}.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def q(sql):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', sql], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def extract(payloads, out, run_id='psa-load-test'):
    r = subprocess.run([sys.executable, str(LOAD / 'extract.py'), '--payloads', str(payloads), '--out', str(out),
                        '--run-id', run_id, '--as-of', AS_OF, '--synthetic'], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def load(run, out, apply=True):
    r = subprocess.run([sys.executable, str(LOAD / 'load.py'), '--run', str(run), '--out', str(out), '--run-by', 'test',
                        *(['--apply'] if apply else []), '-d', DB], capture_output=True, text=True)
    return r


def report(r):
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def reconcile(out, explained=None):
    return subprocess.run([sys.executable, str(LOAD / 'reconcile.py'), '--controls', str(LOAD / 'fixture' / 'controls.csv'),
                           '--out', str(out), *(['--explained', str(explained)] if explained else []), '-d', DB],
                          capture_output=True, text=True)


@pytest.fixture(scope='module')
def run(tmp_path_factory):
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'core/seed.sh', 'psa/migrate.sh'):
            subprocess.run(['bash', str(ROOT / 'blueprint' / script), '-d', DB], check=True, capture_output=True)
        subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', str(LOAD / 'fixture' / 'workday_ids.sql')],
                       check=True, capture_output=True)
        out = tmp_path_factory.mktemp('run')
        summary = extract(PAYLOADS, out)
        yield out, summary
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_extract_builds_a_valid_staging_run_from_the_source_map(run):
    out, summary = run
    from staging.validate import validate
    m = validate(out)
    assert set(m['schemas']) == {'core', 'psa'} and m['schemas']['psa']['source'].startswith('synthetic:')
    assert {k: v['rows'] for k, v in summary['tables'].items()} == {
        'core.party': 2, 'psa.customer_account': 2, 'psa.customer_contract': 2, 'psa.project': 2,
        'psa.contract_line': 3, 'psa.time_entry': 6, 'psa.rate_card': 1, 'psa.rate_card_line': 3, 'psa.project_task': 2,
        'psa.invoice': 1, 'psa.invoice_line': 2, 'psa.billable_transaction': 7, 'psa.invoice_line_source': 2}
    assert summary['left_out'] == {'psa.time_entry': {'not_approved_in_workday': 1}}   # submitted time waits for Workday
    payloads = json.loads((out / 'payloads.json').read_text())
    assert set(payloads) == {'Get_Customers.json', 'Get_Customer_Contracts.json', 'Get_Projects.json', 'PSA_Project_Time.json',
                             'Get_Contract_Rate_Sheets.json', 'Get_Project_Plans.json', 'Get_Customer_Invoices.json',
                             'PSA_Billable_Transactions.json', 'PSA_Invoice_Proposals.json'}
    import hashlib
    for f, p in payloads.items():
        assert p['sha256'] == hashlib.sha256((PAYLOADS / f).read_bytes()).hexdigest()


def test_every_column_the_load_writes_comes_from_the_source_map(run):
    loader = _module('load')
    smap = {(r['table'], r['column']): r for r in csv.DictReader(open(ROOT / 'blueprint/psa/source_map/source_map.csv'))}
    for t in loader.ORDER:
        if t == 'party':
            continue
        rules = loader.TABLES[t][4]
        for c in loader.mapped_columns(t):
            assert c in rules or smap[(t, c)]['source_type'] in ('wws', 'raas'), (t, c)


def test_a_dry_run_counts_everything_and_writes_nothing(run, tmp_path):
    out, _ = run
    rep = report(load(out, tmp_path, apply=False))
    assert rep['applied'] is False and rep['tables']['project'] == {'inserted': 2}
    assert q("select count(*) from psa.project") == '0'
    assert q("select count(*) from external_ref where object = 'project'") == '0'


def snapshot():
    """Every loaded row, whole (updated_at included), and the batch row count: equal means nothing changed."""
    return [q(f"select md5(coalesce(string_agg(t::text, '|' order by t::text), '')) from {t} t")
            for t in ('party', 'psa.customer_account', 'psa.customer_contract', 'psa.project', 'psa.contract_line',
                      'psa.time_entry', 'psa.billable_transaction', 'psa.rate_card', 'psa.rate_card_line', 'psa.project_task',
                      'psa.invoice', 'psa.invoice_line', 'psa.invoice_line_source', 'external_ref')] + [q("select count(*) from load_batch_row")]


def test_load_then_rerun_changes_no_rows(run, tmp_path):
    out, _ = run
    first = report(load(out, tmp_path / 'one'))
    assert first['tables'] == {'party': {'inserted': 2}, 'customer_account': {'inserted': 2},
                               'customer_contract': {'inserted': 2}, 'project': {'inserted': 2},
                               'contract_line': {'inserted': 3}, 'time_entry': {'inserted': 5, 'rejected': 1},
                               'rate_card': {'inserted': 1}, 'rate_card_line': {'inserted': 3}, 'project_task': {'inserted': 2},
                               'invoice': {'inserted': 1}, 'invoice_line': {'inserted': 2}, 'invoice_line_source': {'inserted': 2},
                               # five billing lines bill time PSA billed itself: matched (one moves to invoiced), never
                               # inserted again; the fixed fee line is new; the unloaded worker's line is rejected
                               'billable_transaction': {'matched': 4, 'updated': 1, 'inserted': 1, 'rejected': 1}}
    before = snapshot()
    second = report(load(out, tmp_path / 'two'))
    assert all(set(v) <= {'unchanged', 'rejected'} for v in second['tables'].values()), second
    assert second['rejected'] == 2
    after = snapshot()
    assert before == after
    # approved time is billed by the usual trigger, priced from the rate sheet loaded before it, as an import
    assert q("select string_agg(distinct source, ',') from psa.time_entry") == 'import'
    assert q("select count(*) || ' ' || count(project_transaction_id) || ' ' || count(*) filter (where status = 'on_hold') "
             "from psa.billable_transaction") == '6 5 0'
    assert q("select count(*) from external_ref where object = 'billing_line'") == '6'


def test_every_loaded_row_keeps_its_workday_id_and_traces_to_its_payload(run):
    rows = q("""select t, x.external_id, a ->> 'workday_id', a ->> 'workday_record' from (
                  select 'customer_contract' t, 'customer_contract' o, id, attributes a from psa.customer_contract
                  union all select 'project', 'project', id, attributes from psa.project
                  union all select 'contract_line', 'customer_contract_line', id, attributes from psa.contract_line
                  union all select 'time_entry', 'time_block', id, attributes from psa.time_entry
                  union all select 'customer_account', 'customer', party_id, attributes from psa.customer_account
                  union all select 'rate_card', 'rate_sheet', id, attributes from psa.rate_card
                  union all select 'project_task', 'project_task', id, attributes from psa.project_task
                  union all select 'invoice', 'customer_invoice', id, attributes from psa.invoice) r
                left join external_ref x on x.system = 'workday' and x.object = r.o and x.internal_id = r.id""").splitlines()
    assert len(rows) == 18
    for line in rows:
        t, ext, wid, record = line.split('|')
        assert ext == wid and wid, line
        find_record = _module('extract').find_record
        assert record.endswith(f'[{wid}]'), line          # named by Workday id, not by its place in the payload
        assert find_record(PAYLOADS, record) is not None, line   # and that record is in the staged payload


def test_a_reordered_or_repaged_pull_changes_no_rows(run, tmp_path):
    payloads = tmp_path / 'payloads'
    shutil.copytree(PAYLOADS, payloads)
    for f, path in (('PSA_Project_Time.json', ('Report_Entry',)),
                    ('Get_Customer_Contracts.json', ('pages', 0, 'Response_Data', 'Customer_Contract')),
                    ('Get_Projects.json', ('pages', 0, 'Response_Data', 'Project')),
                    ('PSA_Billable_Transactions.json', ('Report_Entry',)), ('PSA_Invoice_Proposals.json', ('Report_Entry',)),
                    ('Get_Contract_Rate_Sheets.json', ('pages', 0, 'Response_Data', 'Contract_Rate_Sheet', 0,
                                                       'Contract_Rate_Sheet_Data', 'Rate_Sheet_Line_Data'))):
        doc = json.loads((payloads / f).read_text())
        node = doc
        for k in path[:-1]:
            node = node[k]
        node[path[-1]].reverse()
        (payloads / f).write_text(json.dumps(doc))
    load(run[0], tmp_path / 'first')                     # whatever ran before, the fixture is loaded
    before = snapshot()
    out = tmp_path / 'run'
    extract(payloads, out, run_id='psa-load-reordered')
    rep = report(load(out, tmp_path / 'out'))
    assert all(set(v) <= {'unchanged', 'rejected'} for v in rep['tables'].values()), rep
    assert snapshot() == before


def test_rejects_name_the_row_and_reason_without_values(run, tmp_path):
    out, _ = run
    load(out, tmp_path)
    rejects = list(csv.DictReader(open(tmp_path / 'rejects.csv')))
    assert [(r['table'], r['workday_id']) for r in rejects] == [('billable_transaction', '7e000000000000000000000000000007'),
                                                               ('time_entry', 'ee000000000000000000000000000007')]
    for r in rejects:
        assert 'employment_id: Workday employment b0b00000000000000000000000000009 is not in this run or the target' == r['reason']


def test_reconciliation_lists_every_difference_and_fails_until_explained(run, tmp_path):
    r = reconcile(tmp_path)
    assert r.returncode == 1
    diffs = [x for x in r.stdout.splitlines() if 'UNEXPLAINED' in x]
    assert len(diffs) == 2      # the rejected worker's 5 hours and their 750; rates, invoices and billing agree
    rows = {(x['metric'], x['project_code']): x for x in csv.DictReader(open(tmp_path / 'reconciliation.csv'))}
    assert len(rows) == 8
    assert rows[('open_contract_value', 'PRJ-9001')]['difference'] == '0.00'
    assert rows[('unbilled_hours', 'PRJ-9001')]['difference'] == '-5.0000'
    assert rows[('unbilled_hours', 'PRJ-9002')]['difference'] == '0.0000'
    assert rows[('unbilled_amount', 'PRJ-9001')]['difference'] == '-750.00'
    assert rows[('unbilled_amount', 'PRJ-9002')]['difference'] == '0.00'
    assert rows[('open_invoice_amount', 'PRJ-9001')]['difference'] == '0.00'
    assert rows[('open_invoice_amount', 'PRJ-9001')]['target'] == '11125.00'
    explained = tmp_path / 'explained.csv'
    explained.write_text('metric,key,reason\n'
                         'unbilled_hours,dd000000000000000000000000000001,time block 7: worker not loaded yet (rejects.csv)\n'
                         'unbilled_amount,dd000000000000000000000000000001,time block 7: worker not loaded yet (rejects.csv)\n')
    assert reconcile(tmp_path, explained).returncode == 0


def test_a_tenant_run_is_refused_until_a_psa_loader_login_exists(run, tmp_path):
    out, _ = run
    other = tmp_path / 'run'
    shutil.copytree(out, other)
    m = json.loads((other / 'manifest.json').read_text())
    for s in m['schemas'].values():
        s['source'] = 'recorded:tenant'
    (other / 'manifest.json').write_text(json.dumps(m))
    r = load(other, tmp_path / 'out')
    assert r.returncode != 0 and 'not synthetic' in r.stderr


def test_a_weekly_rerun_updates_in_place_and_refuses_to_change_approved_time(run, tmp_path):
    payloads = tmp_path / 'payloads'
    shutil.copytree(PAYLOADS, payloads)
    p = json.loads((payloads / 'Get_Projects.json').read_text())
    p['pages'][0]['Response_Data']['Project'][0]['Project_Data']['Project_Name'] = 'Harbourline booking platform, phase 2'
    (payloads / 'Get_Projects.json').write_text(json.dumps(p))
    t = json.loads((payloads / 'PSA_Project_Time.json').read_text())
    t['Report_Entry'][0]['Quantity'] = '8'                 # Workday changed approved hours
    t['Report_Entry'][5]['Status'] = 'Approved'            # submitted time Workday has since approved
    (payloads / 'PSA_Project_Time.json').write_text(json.dumps(t))
    q("update psa.project set attributes = attributes || '{\"health_note\": \"kept\"}' where code = 'PRJ-9001'")
    out = tmp_path / 'run'
    extract(payloads, out, run_id='psa-load-week-2')
    rep = report(load(out, tmp_path / 'out'))
    assert rep['tables']['project'] == {'updated': 1, 'unchanged': 1}
    assert rep['tables']['time_entry'] == {'unchanged': 4, 'inserted': 1, 'rejected': 2}
    assert q("select name || ' ' || (attributes ->> 'health_note') from psa.project where code = 'PRJ-9001'") == \
        'Harbourline booking platform, phase 2 kept'
    rejects = {r['workday_id']: r['reason'] for r in csv.DictReader(open(tmp_path / 'out' / 'rejects.csv'))}
    assert 'approved time cannot be changed' in rejects['ee000000000000000000000000000001']
    assert q("select count(*) from external_ref where object = 'project'") == '2'


def test_a_removed_target_row_and_a_rejected_customer_account_are_reported(run, tmp_path):
    out, _ = run
    load(out, tmp_path / 'first')
    line = q("select id from psa.contract_line where line_number = 2")
    q(f"delete from psa.contract_line where id = '{line}'")
    rep = report(load(out, tmp_path / 'out'))
    assert rep['tables']['contract_line'] == {'unchanged': 2, 'rejected': 1}
    rejects = {r['staging_key']: r['reason'] for r in csv.DictReader(open(tmp_path / 'out' / 'rejects.csv'))}
    assert 'no longer there' in rejects[line]
    # a customer the database refuses takes its account, contracts and projects with it
    payloads = tmp_path / 'payloads'
    shutil.copytree(PAYLOADS, payloads)
    c = json.loads((payloads / 'Get_Customers.json').read_text())
    c['pages'][0]['Response_Data']['Customer'].append({
        'Customer_Reference': {'ID': [{'type': 'WID', 'value': 'c5000000000000000000000000000003'}]},
        'Customer_Data': {'Customer_ID': 'CUS-9001', 'Customer_Name': 'Duplicate number',     # party_number is taken
                          'Customer_Status_Data': {'Customer_Status_Value_Reference': {'ID': [{'type': 'Customer_Status_ID', 'value': 'Active'}]}}}})
    (payloads / 'Get_Customers.json').write_text(json.dumps(c))
    p = json.loads((payloads / 'Get_Projects.json').read_text())
    extra = json.loads(json.dumps(p['pages'][0]['Response_Data']['Project'][1]))
    extra['Project_Reference']['ID'][0]['value'] = 'dd000000000000000000000000000003'
    extra['Project_Data']['Workday_Project_ID'] = 'PRJ-9003'
    extra['Project_Data']['Customer_Reference']['ID'][0]['value'] = 'c5000000000000000000000000000003'
    p['pages'][0]['Response_Data']['Project'].append(extra)
    (payloads / 'Get_Projects.json').write_text(json.dumps(p))
    run2 = tmp_path / 'run2'
    extract(payloads, run2, run_id='psa-load-bad-account')
    rep = report(load(run2, tmp_path / 'out2', apply=False))
    rejects = {(r['table'], r['workday_id']): r['reason'] for r in csv.DictReader(open(tmp_path / 'out2' / 'rejects.csv'))}
    assert rejects[('party', 'c5000000000000000000000000000003')].startswith('23505')        # unique violation, values masked
    assert 'CUS-9001' not in rejects[('party', 'c5000000000000000000000000000003')]
    assert ('customer_account', 'c5000000000000000000000000000003') in rejects
    assert 'customer_account' in rejects[('project', 'dd000000000000000000000000000003')]


def test_billing_lines_match_psa_billing_and_a_different_price_or_a_hold_is_refused(run, tmp_path):
    """PSA-024: a Workday billing line for time PSA billed is matched to PSA's own priced row, never inserted again. A
    load never reprices that row, and moves its status only to invoiced: a hold or write-off is a person's decision."""
    out, _ = run
    load(out, tmp_path / 'first')
    psa_row = q("""select b.id from psa.billable_transaction b join psa.project_transaction pt on pt.id = b.project_transaction_id
                   join external_ref x on x.internal_id = pt.source_id and x.object = 'time_block'
                  where x.external_id = 'ee000000000000000000000000000001'""")
    assert q("select internal_id from external_ref where object = 'billing_line' "
             "and external_id = '7e000000000000000000000000000001'") == psa_row
    assert q(f"select status || ' ' || amount || ' ' || (invoice_line_id is not null) from psa.billable_transaction "
             f"where id = '{psa_row}'") == 'invoiced 1125.00 true'
    payloads = tmp_path / 'payloads'
    shutil.copytree(PAYLOADS, payloads)
    b = json.loads((payloads / 'PSA_Billable_Transactions.json').read_text())
    b['Report_Entry'][1]['Extended_Amount'] = '1300.00'       # Workday priced block 2 differently
    b['Report_Entry'][2]['Billing_Status'] = 'On_Hold'        # and holds block 3
    (payloads / 'PSA_Billable_Transactions.json').write_text(json.dumps(b))
    before = snapshot()
    run2 = tmp_path / 'run2'
    extract(payloads, run2, run_id='psa-load-billing-changed')
    rep = report(load(run2, tmp_path / 'out'))
    assert rep['tables']['billable_transaction'] == {'unchanged': 4, 'rejected': 3}
    rejects = {r['workday_id']: r['reason'] for r in csv.DictReader(open(tmp_path / 'out' / 'rejects.csv'))}
    assert 'differ on quantity, amount' in rejects['7e000000000000000000000000000002']
    assert "a person's decision" in rejects['7e000000000000000000000000000003']
    assert '1300' not in rejects['7e000000000000000000000000000002']
    assert snapshot()[:-1] == before[:-1]                    # nothing changed but the batch log


def test_invoices_load_as_workday_has_them_and_their_lines_never_change(run, tmp_path):
    out, _ = run
    load(out, tmp_path / 'first')
    assert q("select invoice_number || ' ' || status || ' ' || (select sum(amount) from psa.invoice_line l where l.invoice_id = i.id) "
             "from psa.invoice i") == 'INV-W-1001 approved 11125.00'
    assert q("select net_amount || ' ' || total_amount from psa.invoice") == '11125.00 11125.00'   # a reversal copies these
    assert q("select count(*) from psa.invoice_line_source where released_at is null") == '2'
    payloads = tmp_path / 'payloads'
    shutil.copytree(PAYLOADS, payloads)
    inv = json.loads((payloads / 'Get_Customer_Invoices.json').read_text())
    inv['pages'][0]['Response_Data']['Customer_Invoice'][0]['Customer_Invoice_Data'][
        'Customer_Invoice_Line_Replacement_Data'][0]['Memo'] = 'Edited in Workday'
    (payloads / 'Get_Customer_Invoices.json').write_text(json.dumps(inv))
    before = snapshot()
    run2 = tmp_path / 'run2'
    extract(payloads, run2, run_id='psa-load-invoice-edited')
    rep = report(load(run2, tmp_path / 'out'))
    assert rep['tables']['invoice_line'] == {'unchanged': 2} and rep['tables']['invoice'] == {'unchanged': 1}
    assert snapshot()[:-1] == before[:-1]
