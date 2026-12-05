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


def test_no_tenant_data():
    """The map is built from the public KB only: no tenant host or URL appears in either file."""
    for f in ('source_map.csv', 'raas_reports.csv'):
        text = (ROOT / 'blueprint/psa/source_map' / f).read_text().lower()
        assert 'myworkday.com' not in text and 'http' not in text
