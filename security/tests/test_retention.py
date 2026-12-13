"""SEC-011 retention schedule checks: every sensitivity class has a period, candidates and leavers are covered,
and every row names a legal basis (still a placeholder until counsel confirms it)."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEDULE = ROOT / 'security' / 'privacy' / 'retention.csv'
REGISTER = ROOT / 'security' / 'sensitivity' / 'register.csv'
DECISION = ROOT / 'docs' / 'decisions' / 'SEC-011-erasure-and-retention.md'


def rows():
    with SCHEDULE.open(newline='') as f:
        return list(csv.DictReader(f))


def test_every_register_class_has_an_employee_row():
    with REGISTER.open(newline='') as f:
        classes = {r['sensitivity_class'] for r in csv.DictReader(f)}
    have = {r['class'] for r in rows() if r['subject'] == 'employee'}
    assert classes - have == set(), f'classes with no retention row: {sorted(classes - have)}'


def test_candidates_and_leavers_are_covered():
    subjects = {r['subject'] for r in rows()}
    assert {'candidate', 'leaver'} <= subjects


def test_every_row_has_a_period_an_action_and_a_basis():
    for r in rows():
        for k in ('period', 'action', 'legal_basis', 'basis_status', 'why'):
            assert r[k].strip(), f"{r['subject']}/{r['class']}: empty {k}"
        assert r['basis_status'] in ('placeholder', 'confirmed', 'n/a'), r
        if r['period'] not in ('none', 'life of the system') and not r['period'].startswith(('follows', 'the longest')):
            assert r['starts'].strip(), f"{r['subject']}/{r['class']}: a period needs the date it starts from"


def test_the_decision_record_names_the_schedule():
    assert 'security/privacy/retention.csv' in DECISION.read_text()


def test_the_erasure_hold_uses_the_scheduled_employment_period():
    """core 0067 holds a leaver for core_retention_employment_years(); it must match the schedule's employment row."""
    years = {r['class']: r['period'] for r in rows() if r['subject'] == 'employee'}['employment']
    sql = (ROOT / 'blueprint' / 'core' / 'migrations' / '0067_person_erasure.sql').read_text()
    assert f"core_retention_employment_years() returns int language sql immutable as $$ select {years.split()[0]} $$" in sql


def test_the_candidate_hold_uses_the_scheduled_candidate_period():
    """core 0067 holds a rejected candidate for core_retention_candidate_months(); it must match the candidate row."""
    period = {r['subject']: r['period'] for r in rows()}['candidate']
    assert period.endswith(' months'), period
    sql = (ROOT / 'blueprint' / 'core' / 'migrations' / '0067_person_erasure.sql').read_text()
    assert f"core_retention_candidate_months() returns int language sql immutable as $$ select {period.split()[0]} $$" in sql


def test_the_payslip_hold_uses_the_scheduled_payslip_period():
    """core 0078 holds a person's erasure for core_retention_payslip_years() after the tax year of a payslip; it must
    match the payslip row, which is the compensation period."""
    by = {r['class']: r for r in rows() if r['subject'] == 'employee'}
    assert by['payslip']['period'] == by['compensation']['period']
    sql = (ROOT / 'blueprint' / 'core' / 'migrations' / '0078_payslips.sql').read_text()
    assert f"core_retention_payslip_years() returns int language sql immutable as $$ select {by['payslip']['period'].split()[0]} $$" in sql
