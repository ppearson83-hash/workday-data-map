"""PSA-015: the PSA migration source map covers every column of every PSA-owned table exactly once, every named
operation resolves in the KB, every column without a source says what the load does instead, and the custom report
list covers billable transactions, invoice proposals, utilisation and budget vs actual."""
import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('psa_source_map', ROOT / 'blueprint/psa/source_map/build.py')
sm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sm)

ROWS, REPORTS = sm.build()


def test_rules_hold():
    assert sm.problems(ROWS, REPORTS) == []


def test_committed_files_are_current():
    assert (ROOT / 'blueprint/psa/source_map/source_map.csv').read_text() == sm.render(ROWS, sm.MAP_HEADER)
    assert (ROOT / 'blueprint/psa/source_map/raas_reports.csv').read_text() == sm.render(REPORTS, sm.RAAS_HEADER)


def test_a_missing_column_fails():
    assert any('no row in source_map.csv' in p for p in sm.problems(ROWS[1:], REPORTS))


def test_a_duplicate_or_unresolved_row_fails():
    dup = ROWS + [dict(ROWS[0])]
    assert any('exactly one expected' in p for p in sm.problems(dup, REPORTS))
    wws = next(r for r in ROWS if r['source_type'] == 'wws')
    bad = [dict(r, op_id='Resource_Management.Get_Nothing_At_All') if r is wws else r for r in ROWS]
    assert any('does not resolve' in p for p in sm.problems(bad, REPORTS))


def test_no_source_needs_a_default_or_step():
    none = next(r for r in ROWS if r['source_type'] == 'none')
    bad = [dict(r, default_or_step='') if r is none else r for r in ROWS]
    assert any('no default or manual step' in p for p in sm.problems(bad, REPORTS))


def test_reports_cover_the_four_areas():
    areas = {r['area'] for r in REPORTS}
    assert {'billable transactions', 'invoice proposals', 'utilisation', 'budget vs actual'} <= areas
    bad = [r for r in REPORTS if r['area'] != 'utilisation']
    assert any('no report for utilisation' in p for p in sm.problems(ROWS, bad))


def test_inferred_rows_are_marked():
    for r in ROWS:
        if r['rule'] in ('synonym', 'rest', 'raas', 'wws_no_field_list', 'lake'):
            assert r['inferred'] == 'yes', r
        if r['rule'] == 'exact':
            assert r['confidence'] == 'high' and r['inferred'] == 'no', r


def test_known_answers():
    by = {(r['table'], r['column']): r for r in ROWS}
    p = by[('project', 'start_date')]
    assert (p['source_type'], p['op_id'], p['confidence']) == ('wws', 'Resource_Management.Get_Projects', 'high')
    assert p['field_path'] == '/Response_Data/Project/Project_Data/Start_Date'
    c = by[('customer_contract', 'company_id')]
    assert c['field_path'].endswith('/Customer_Contract_Data/Company_Reference')
    assert by[('time_entry', 'project_id')]['raas_report'] == 'PSA_Project_Time'
    assert by[('billable_transaction', 'amount')]['raas_report'] == 'PSA_Billable_Transactions'
    assert by[('project', 'id')]['source_type'] == 'none'
    assert by[('forecast_threshold', 'project_id')]['default_or_step'] == sm.NATIVE_STEP


def test_fields_stay_inside_their_entity():
    """A header never takes a child list's field, and a merged table never takes its own key as a link."""
    by = {(r['table'], r['column']): r for r in ROWS}
    for t, c, bad in [('worker_profile', 'location', '/Education_Data/'), ('expense_report', 'employment_id', 'Attendee'),
                      ('revenue_schedule', 'total_amount', 'Installment'), ('schedule', 'total_amount', 'Installment'),
                      ('project_phase', 'start_date', 'Task_Data'), ('invoice_line', 'tax_amount', 'Tax_Code_Data'),
                      ('project_transaction', 'project_id', '/Response_Data/Project/Project_Reference'),
                      ('billing_installment', 'amount', 'Line_Data')]:
        assert bad not in by[(t, c)]['field_path'], (t, c, by[(t, c)]['field_path'])
    assert by[('contract_line', 'start_date')]['field_path'].endswith(
        '/Customer_Contract_Line_Replacement_Data/Customer_Contract_Line_Start_Date')
    assert by[('contract_line', 'contract_id')]['field_path'] == '/Response_Data/Customer_Contract/Customer_Contract_Reference'


def test_a_field_not_in_the_operation_fails():
    row = next(r for r in ROWS if r['rule'] == 'exact')
    bad = [dict(r, field_path=r['field_path'] + '_Nope') if r is row else r for r in ROWS]
    assert any('is not a response field' in p for p in sm.problems(bad, REPORTS))


def test_guessed_fields_are_workday_names_and_unmatched_rows_are_not_certain():
    vocab = set(sm.workday_vocabulary().values())
    for r in ROWS:
        if r['rule'] in ('rest', 'wws_no_field_list', 'lake'):
            assert r['field_path'] in vocab and r['confidence'] == 'low', r
        if r['rule'] == 'unmatched':
            assert (r['confidence'], r['inferred']) == ('low', 'yes'), r


def test_column_definitions_and_fallbacks():
    defs = sm.column_defs()
    assert 'NOT NULL' in defs[('project_budget_line', 'budget_version_id')].upper()  # ALTER ... SET NOT NULL
    assert sm.split_top('ADD COLUMN a numeric(18,2) NOT NULL DEFAULT 0, ADD COLUMN b text') == [
        'ADD COLUMN a numeric(18,2) NOT NULL DEFAULT 0', ' ADD COLUMN b text']
    assert sm.fallback('t', 'c', "numeric(18,2) NOT NULL DEFAULT 0") == 'database default (0)'
    assert sm.fallback('t', 'c', 'text') == 'left null'
    assert sm.fallback('t', 'x_id', 'uuid NOT NULL REFERENCES x(id)').startswith('manual step: the loader resolves')
    assert sm.fallback('t', 'c', 'text NOT NULL').startswith('manual step: required')
    by = {(r['table'], r['column']): r for r in ROWS}
    assert by[('project_budget_line', 'budget_version_id')]['raas_report'] == 'PSA_Budget_vs_Actual'


def test_an_override_wins_and_an_unused_one_fails(tmp_path, monkeypatch):
    f = tmp_path / 'overrides.csv'
    f.write_text('table,column,source_type,workday_table,op_id,field_path,raas_report,confidence,inferred,default_or_step,note\n'
                 'project,code,wws,project,Resource_Management.Get_Projects,'
                 '/Response_Data/Project/Project_Data/Project_ID,,high,no,,reviewed\n'
                 'project,no_such_column,none,,,,,high,no,left null,\n')
    monkeypatch.setattr(sm, 'OVERRIDES', f)
    rows, reports = sm.build()
    r = next(x for x in rows if (x['table'], x['column']) == ('project', 'code'))
    assert (r['rule'], r['note'], r['field_path']) == ('override', 'reviewed', '/Response_Data/Project/Project_Data/Project_ID')
    assert any('project.no_such_column' in p for p in sm.problems(rows, reports))
    monkeypatch.setattr(sm, 'OVERRIDES', sm.HERE / 'overrides.csv')
    sm.build()


def test_check_mode_reports_a_stale_file(tmp_path, monkeypatch, capsys):
    stale = tmp_path / 'source_map.csv'
    stale.write_text('table,column\n')
    monkeypatch.setattr(sm, 'MAP_FILE', stale)
    assert sm.main(['--check']) == 1
    assert 'is stale' in capsys.readouterr().err


def test_no_tenant_data():
    """The map is built from the public KB only: no tenant host or URL appears in either file."""
    for f in ('source_map.csv', 'raas_reports.csv'):
        text = (ROOT / 'blueprint/psa/source_map' / f).read_text().lower()
        assert 'myworkday.com' not in text and 'http' not in text and 'workday.com' not in text
        assert '@' not in text  # no e-mail addresses or tenant user names
