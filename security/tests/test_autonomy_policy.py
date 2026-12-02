"""SEC-002 and SEC-001 data checks (run by pytest in CI)."""
import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('check_policy', ROOT / 'security' / 'check_policy.py')
cp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cp)


def test_policy_checks_pass():
    assert cp.check() == []


def test_every_kb_process_has_one_tier_and_the_minimum_scope_is_covered():
    rows = cp.read_csv(cp.AUT / 'commands.csv')
    ids = {r['command_id'] for r in rows}
    psa = {f"psa/{r['bp_id']}" for r in cp.read_csv(ROOT / 'kb/snapshot/psa/security/bp_security.csv')}
    assert len(psa) >= 24 and psa <= ids
    for bp in ('hire', 'change_job', 'request_compensation_change', 'request_time_off', 'termination'):
        assert f'hr/{bp}' in ids


def test_money_and_employment_are_human_only():
    by = {r['command_id']: r['tier'] for r in cp.read_csv(cp.AUT / 'commands.csv')}
    for cid in ('hr/hire', 'hr/termination', 'hr/request_compensation_change', 'hr/payroll_input', 'psa/customer_invoice_event',
                'psa/revenue_recognition_schedule_event', 'psa/supplier_invoice_event', 'finance/accounting_journal_event',
                'finance/ad_hoc_payment_event', 'finance/supplier_change_event', 'finance/payment_election_enrollment_event'):
        assert by[cid] == 'human_only', cid


def test_check_catches_missing_and_wrong_tiers(tmp_path, monkeypatch):
    src = cp.AUT
    for f in src.iterdir():
        (tmp_path / f.name).write_bytes(f.read_bytes())
    monkeypatch.setattr(cp, 'AUT', tmp_path)
    rows = cp.read_csv(tmp_path / 'commands.csv')

    def write(rs):
        with (tmp_path / 'commands.csv').open('w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
            w.writeheader(); w.writerows(rs)

    write([r for r in rows if r['command_id'] != 'hr/hire'])
    assert any('hr/hire has no tier' in e for e in cp.check())
    write([{**r, 'tier': 'draft_only', 'family': ''} if r['command_id'] == 'hr/hire' else r for r in rows])
    assert any('hr/hire: in a human_only family' in e for e in cp.check())
    write([{**r, 'tier': 'rule_completed', 'rule_id': ''} if r['command_id'] == 'psa/create_project' else r for r in rows])
    assert any('psa/create_project: rule_completed needs a rule_id' in e for e in cp.check())
    write([{**r, 'tier': 'auto'} if r['command_id'] == 'psa/create_project' else r for r in rows])
    assert any('tier "auto"' in e for e in cp.check())


def test_truth_table_is_complete():
    rows = cp.read_csv(ROOT / 'security' / 'identity' / 'truth_table.csv')
    assert len(rows) >= 6
    assert {r['expected'] for r in rows} == {'allow', 'deny'}
    assert all(r['case_id'] and r['person'] and r['action'] and r['target'] and r['why'] for r in rows)
