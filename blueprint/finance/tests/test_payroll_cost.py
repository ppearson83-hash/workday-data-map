"""FIN-013: payroll cost interface. A payroll results file (payroll/spec.yaml, an inbound integration engine spec) is
read by payroll/load.py and imported whole or not at all; the journal posts by cost center through the posting rules;
labour cost moves to projects from approved PSA time; a second file for a period replaces the first only by reversing
it; individual pay is readable only with the compensation grant. Reuses the FIN-007 fixture. Needs PGHOST.
"""
import copy
import csv
import hashlib
import json
import sys
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from test_subledger_posting import CO, CO2, db, pid  # noqa: F401  (db is a fixture)

PAYROLL = Path(__file__).resolve().parents[1] / 'payroll'
sys.path.insert(0, str(PAYROLL))


def loader():
    """payroll/load.py needs the engine's dependencies (PyYAML, lxml): engine/requirements.lock, not the root lock."""
    pytest.importorskip('yaml')
    pytest.importorskip('lxml')
    import load
    return load

CC = {'W-PR-1': '5eed0000-0000-4000-8000-0000000000c0', 'W-PR-2': '5eed0000-0000-4000-8000-0000000000c2',
      'W-PR-3': '5eed0000-0000-4000-8000-0000000000c2'}   # CC100, CC300, CC300
COMPANY_ORG = '5eed0000-0000-4000-8000-0000000000b1'
PRJ = '5eed0000-0000-4000-8000-0000000000e1'


@pytest.fixture(scope='module')
def pr(db):
    emp = {}
    for i, (w, cc) in enumerate(CC.items()):
        e = str(uuid.uuid4())
        emp[w] = e
        db.run(f"""
          insert into person (id, public_id, preferred_name, legal_name) values ('{e}', 'P-PR-{i}', '{w}', '{{"given":"{w}"}}');
          insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
            values ('{e}', '{e}', '{w}', 'employee', 'active', '2024-01-01');
          with ev as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                      values ('worker.hired', 'employment', '{e}', 'seed') returning id)
          insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
            select '{e}', u, t, daterange('2024-01-01', null), ev.id from ev,
                   (values ('{COMPANY_ORG}'::uuid, 'company'), ('{cc}'::uuid, 'cost_center')) v(u, t);""")
    # PSA's project and time tables, as PSA-004 defines them (the columns Finance reads).
    db.run(f"""
      create table project (id uuid primary key, code text unique, company_id uuid not null);
      create table time_entry (id uuid primary key default gen_random_uuid(), employment_id uuid not null, project_id uuid,
                               work_date date not null, hours numeric(6,2) not null, status text not null);
      insert into project values ('{PRJ}', 'PRJ-PAY', '{CO}');
      insert into time_entry (employment_id, project_id, work_date, hours, status) values
        ('{emp['W-PR-1']}', '{PRJ}', '2026-12-13', 30, 'approved'),
        ('{emp['W-PR-1']}', null, '2026-12-14', 10, 'approved'),
        ('{emp['W-PR-1']}', '{PRJ}', '2026-12-15', 50, 'draft'),
        ('{emp['W-PR-2']}', '{PRJ}', '2026-12-12', 8, 'approved');
      -- ctrl also runs payroll: the compensation grant for everyone.
      insert into role_assignment (position_id, role_code, scope) values ('{pid('ctrl')}', 'payroll_admin', 'all');""")
    db.emp = emp
    return db


def payload(**over):
    """The payload load.py builds from sample.csv (test_the_loader_builds_the_payload_the_tests_send checks they agree)."""
    rows = list(csv.reader((PAYROLL / 'sample.csv').read_text().splitlines()))
    head, det, tr = rows[0], rows[1:-1], rows[-1]
    p = {'company_code': head[1], 'period_start': head[2], 'period_end': head[3], 'pay_date': head[4],
         'provider': 'Demo payroll', 'file_name': 'sample.csv',
         'trailer': {'records': int(tr[1]), 'headcount': int(tr[2]), 'gross': float(tr[3]), 'net': float(tr[4]),
                     'employer_cost': float(Decimal(tr[5]) + Decimal(tr[6]))},
         'lines': [{'worker_number': d[1], 'gross': float(d[2]), 'net': float(d[3]), 'employer_tax': float(d[4]),
                    'employer_pension': float(d[5])} for d in det]}
    p['file_sha256'] = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    for k, v in over.items():
        p[k] = v
    return p


def imp(db, p, who='acct', check=True, agent=None):
    r = db.as_person(who, f"select fin_payroll_import($j${json.dumps(p)}$j$::jsonb)", check=check, agent=agent)
    return json.loads(r.stdout) if r.returncode == 0 else r


def post(db, i, who='acct', dry=False, agent=None, check=True):
    r = db.as_person(who, f"select fin_payroll_post('{i}', {str(dry).lower()})", check=check, agent=agent)
    return json.loads(r.stdout) if r.returncode == 0 else r


def jlines(db, j):
    return json.loads(db.run(f"""select coalesce(json_agg(json_build_object('account', a.code, 'debit', l.debit, 'credit', l.credit,
                                  'dimensions', l.dimensions) order by a.code, l.dimensions::text), '[]')
                                from journal_line l join ledger_account a on a.id = l.ledger_account_id where l.journal_id = '{j}'"""))


def period(k):
    """Each test imports its own three days of December (the open period), so imports never overlap."""
    start = 1 + 3 * k
    return {'period_start': f'2026-12-{start:02d}', 'period_end': f'2026-12-{start + 2:02d}', 'pay_date': f'2026-12-{start + 2:02d}'}


# ---- the file -------------------------------------------------------------------------------------------------------

def test_the_payroll_file_is_an_inbound_engine_spec_and_the_sample_passes_it():
    load = loader()
    s = load.spec()
    from ie import specmodel, validate
    assert s['direction'] == 'inbound' and specmodel.validate(s) == []
    assert validate.validate_csv(s, (PAYROLL / 'sample.csv').read_text())['status'] == 'pass'


def test_the_loader_builds_the_payload_the_tests_send():
    load = loader()
    p = load.build((PAYROLL / 'sample.csv').read_bytes(), json.loads((PAYROLL / 'sample.csv.ctl').read_text()), 'Demo payroll', 'sample.csv')
    assert {k: v for k, v in p.items() if k != 'file_sha256'} == {k: v for k, v in payload().items() if k != 'file_sha256'}


def test_the_loader_refuses_a_file_whose_trailer_or_control_file_does_not_match():
    load = loader()
    raw = (PAYROLL / 'sample.csv').read_bytes()
    ctl = json.loads((PAYROLL / 'sample.csv.ctl').read_text())
    with pytest.raises(load.Refused, match='TotalNet'):
        load.build(raw.replace(b'T,3,3,10000.00,7350.00', b'T,3,3,10000.00,7351.00'), ctl, 'x')
    with pytest.raises(load.Refused, match='control file'):
        load.build(raw, {**ctl, 'total_gross': '9999.00'}, 'x')


# ---- acceptance criteria --------------------------------------------------------------------------------------------

def test_a_file_whose_control_totals_do_not_match_is_refused_whole(pr):
    before = pr.run('select count(*) from fin_payroll_import'), pr.run('select count(*) from fin_payroll_line')
    for change in ({'trailer': {**payload()['trailer'], 'net': 7351}}, {'trailer': {**payload()['trailer'], 'headcount': 4}},
                   {'source_totals': {**payload()['trailer'], 'employer_cost': 1}}):
        r = imp(pr, payload(**period(0), **change), check=False)
        assert r.returncode != 0 and 'control totals do not match, nothing imported' in r.stderr
    assert (pr.run('select count(*) from fin_payroll_import'), pr.run('select count(*) from fin_payroll_line')) == before


def test_the_journal_equals_the_file_and_splits_by_each_workers_cost_center_on_the_pay_date(pr):
    p = payload(**period(1))
    i = imp(pr, p)
    j = post(pr, i['import_id'])['journal_id']
    lines = jlines(pr, j)
    debit = sum(float(x['debit']) for x in lines)
    assert debit == pytest.approx(10000 + 1380 + 500) == sum(float(x['credit']) for x in lines)
    by = {(x['account'], (x['dimensions'] or {}).get('cost_center')): float(x['debit']) - float(x['credit']) for x in lines}
    assert by[('6000', 'CC100')] == 5000 and by[('6000', 'CC300')] == 4000 and by[('6000', None)] == 1000   # W-PR-9 is not in HR
    assert by[('6010', 'CC100')] == 690 and by[('6020', 'CC300')] == 200
    assert by[('2100', None)] == -7350 and by[('2110', None)] == -2650 and by[('2120', None)] == -1380 and by[('2130', None)] == -500
    # Totals only: no line names a worker.
    assert all(set((x['dimensions'] or {})) <= {'cost_center'} for x in lines)
    assert pr.run(f"select journal_source from journal where id = '{j}'") == 'payroll'


def test_workers_not_in_hr_and_active_workers_missing_from_the_file_are_exceptions(pr):
    i = imp(pr, payload(**period(2)))
    exc = json.loads(pr.as_person('acct', f"select json_agg(json_build_array(kind, worker_number) order by kind) from fin_payroll_exceptions('{i['import_id']}')").stdout)
    assert exc == [['missing_from_file', 'W-PR-3'], ['not_in_hr', 'W-PR-9']]
    assert i['exceptions'] == 2


def test_a_second_file_for_a_period_is_refused_unless_it_replaces_the_first_and_then_both_journals_link(pr):
    per = period(3)
    first = imp(pr, payload(**per))
    j1 = post(pr, first['import_id'])['journal_id']
    r = imp(pr, payload(**per), check=False)
    assert r.returncode != 0 and 'already imported' in r.stderr
    same = payload(**per)
    same['file_sha256'] = pr.run(f"select file_sha256 from fin_payroll_import where id = '{first['import_id']}'")
    r = imp(pr, {**same, 'replaces': first['import_id'], 'reason': 'x'}, check=False)
    assert r.returncode != 0 and 'already imported' in r.stderr
    r = imp(pr, payload(**per, replaces=first['import_id']), check=False)
    assert r.returncode != 0 and 'needs a reason' in r.stderr
    lines = copy.deepcopy(payload()['lines'])
    lines[0]['gross'] = 5100.0
    t = {**payload()['trailer'], 'gross': 10100.0}
    second = imp(pr, payload(**per, lines=lines, trailer=t, replaces=first['import_id'], reason='Late overtime'))
    assert second['version'] == 2
    out = post(pr, second['import_id'])
    rv = out['reversal_journal_id']
    assert pr.run(f"select reverses_journal_id from journal where id = '{rv}'") == j1
    old = pr.run(f"select status || ' ' || reversal_journal_id from fin_payroll_import where id = '{first['import_id']}'")
    assert old == f'superseded {rv}'
    net = pr.run(f"""select sum(l.debit - l.credit) from journal_line l join ledger_account a on a.id = l.ledger_account_id
                     where a.code = '6000' and l.journal_id in ('{j1}', '{rv}', '{out['journal_id']}')""")
    assert float(net) == 10100


def test_unposted_replacements_in_between_still_reverse_the_posted_import(pr):
    a = imp(pr, payload(**period(7)))
    ja = post(pr, a['import_id'])['journal_id']
    b = imp(pr, payload(**period(7), replaces=a['import_id'], reason='First correction'))
    c = imp(pr, payload(**period(7), replaces=b['import_id'], reason='Second correction'))
    assert pr.run(f"select status from fin_payroll_import where id = '{b['import_id']}'") == 'superseded'
    out = post(pr, c['import_id'])
    assert out['reversed'] == ja
    assert pr.run(f"select status from fin_payroll_import where id = '{a['import_id']}'") == 'superseded'


def test_labour_cost_moves_to_projects_from_approved_time_only(pr):
    i = imp(pr, payload(**period(4)))
    post(pr, i['import_id'])
    r = json.loads(pr.as_person('acct', f"select fin_payroll_allocate('{i['import_id']}')").stdout)
    # W-PR-1: 30 approved project hours of 40 approved hours (the draft 50 do not count) -> 75% of 5940.
    assert r['allocation'] == [{'cost_center': 'CC100', 'project': 'PRJ-PAY', 'hours': 30, 'amount': 4455.0}]
    lines = jlines(pr, r['journal_id'])
    assert [(x['account'], float(x['debit']), float(x['credit']), x['dimensions']) for x in lines] == [
        ('6050', 4455.0, 0.0, {'cost_center': 'CC100', 'project': 'PRJ-PAY'}), ('6055', 0.0, 4455.0, {'cost_center': 'CC100'})]
    r = pr.as_person('acct', f"select fin_payroll_allocate('{i['import_id']}')", check=False)
    assert r.returncode != 0 and 'not yet allocated' in r.stderr
    # Replacing the period reverses the allocation as well.
    second = imp(pr, payload(**period(4),
                             replaces=i['import_id'], reason='Corrected'))
    out = post(pr, second['import_id'])
    assert out['allocation_reversal_journal_id']
    assert pr.run(f"select reverses_journal_id from journal where id = '{out['allocation_reversal_journal_id']}'") == r_journal(pr, i)


def r_journal(db, i):
    return db.run(f"select allocation_journal_id from fin_payroll_import where id = '{i['import_id']}'")


def test_a_worker_of_another_company_is_not_matched(pr):
    # W-PR-CA works for DEMO-CA. A DEMO-US file naming that number must not attach the line to the Canadian worker.
    e = str(uuid.uuid4())
    pr.run(f"""
      insert into org_unit (id, org_type, code, name, company_id) values ('{e}', 'company', 'DEMO-CA-ORG', 'Demo Canada', '{CO2}');
      insert into person (id, public_id, preferred_name, legal_name) values ('{e}', 'P-PR-CA', 'W-PR-CA', '{{"given":"CA"}}');
      insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
        values ('{e}', '{e}', 'W-PR-CA', 'employee', 'active', '2024-01-01');
      with ev as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                  values ('worker.hired', 'employment', '{e}', 'seed') returning id)
      insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
        select '{e}', '{e}', 'company', daterange('2024-01-01', null), id from ev;""")
    lines = copy.deepcopy(payload()['lines'])
    lines[2]['worker_number'] = 'W-PR-CA'
    i = imp(pr, payload(**period(8), lines=lines))
    assert pr.run(f"select employment_id is null from fin_payroll_line where import_id = '{i['import_id']}' and worker_number = 'W-PR-CA'") == 't'
    exc = json.loads(pr.as_person('acct', f"select json_agg(json_build_array(kind, worker_number) order by kind) from fin_payroll_exceptions('{i['import_id']}')").stdout)
    assert ['not_in_hr', 'W-PR-CA'] in exc


def test_individual_pay_is_readable_only_with_the_compensation_grant(pr):
    i = imp(pr, payload(**period(5)))
    seen = lambda who: pr.as_person(who, f"select string_agg(worker_number, ',' order by line_no) from fin_payroll_lines('{i['import_id']}')").stdout.strip()
    assert seen('acct') == ''                       # a finance role alone sees no individual pay
    n = int(pr.run("select count(*) from read_log where class = 'compensation'"))
    assert seen('ctrl') == 'W-PR-1,W-PR-2'          # payroll_admin: workers in HR only
    assert int(pr.run("select count(*) from read_log where class = 'compensation'")) == n + 2   # SEC-008: each a logged read
    r = pr.as_person('acct', 'select count(*) from fin_payroll_line', check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr


# ---- guards ---------------------------------------------------------------------------------------------------------

def test_only_a_finance_person_imports_and_posts_and_an_agent_can_only_dry_run(pr):
    r = imp(pr, payload(**period(6)), who='buyer', check=False)
    assert r.returncode != 0 and 'finance_accountant' in r.stderr
    r = imp(pr, payload(**period(6)), agent='payroll-bot', check=False)
    assert r.returncode != 0 and 'agent' in r.stderr
    i = imp(pr, payload(**period(6)))
    dry = post(pr, i['import_id'], dry=True, agent='payroll-bot')
    assert dry['errors'] == [] and dry['dry_run'] is True
    assert pr.run(f"select status from fin_payroll_import where id = '{i['import_id']}'") == 'accepted'
    r = post(pr, i['import_id'], agent='payroll-bot', check=False)
    assert r.returncode != 0 and 'agent' in r.stderr


def test_lines_and_exceptions_are_append_only(pr):
    with pytest.raises(AssertionError, match='append-only'):
        pr.run('update fin_payroll_line set gross = 0')
    with pytest.raises(AssertionError, match='append-only'):
        pr.run('delete from fin_payroll_exception')
