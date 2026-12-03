"""PSA-009: estimate at completion, a what-if that writes nothing, and a drift alert. EAC for three seeded projects
equals the checked-in hand calculation (fixtures/eac_hand_calc.csv); forecast_margin with a person swap returns the
margin before and after and leaves every table unchanged (row counts and checksums); time that pushes EAC over the
threshold writes exactly one budget.threshold_crossed per crossing, however many entries or statements it takes; and
the alert names the project, the threshold, the current EAC and the largest contributing variance.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_forecast.py -q
Skipped when no Postgres server answers.
"""
import csv
import json
import os
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = f'psa_forecast_test_{os.getpid()}'
HAND = os.path.join(os.path.dirname(__file__), 'fixtures', 'eac_hand_calc.csv')


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')


def psql(sql):
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB,
                           '-c', 'set search_path = psa, public', '-c', sql], capture_output=True, text=True)


def q(sql):
    r = psql(sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


AUTH = {}


def session(person_id, sql):
    if person_id not in AUTH:      # set once, so later sessions change nothing before they run
        AUTH[person_id] = q(f"update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{person_id}' "
                            f"returning auth_user_id").split('\n')[0]
    return subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB], capture_output=True, text=True,
                          input=f"""begin; set local role core_app; set local search_path = psa, public;
set local request.jwt.claims = '{json.dumps({'sub': AUTH[person_id]})}';
set local app.person_id = '{person_id}';
{sql};
commit;""")


def as_person(person_id, sql):
    r = session(person_id, sql)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def refused(r, words):
    assert r.returncode != 0 and words in r.stderr, r.stderr or r.stdout


def emp(worker):
    return q(f"select id from employment where worker_number = '{worker}'")


def project(code):
    return q(f"select id from project where code = '{code}'")


def manager(code):
    return q(f"select manager_person_id from project where code = '{code}'")


def crossings(pid):
    return int(q(f"select count(*) from event_log where event_type = 'budget.threshold_crossed' and subject_id = '{pid}'"))


def snapshot():
    """Row count and checksum of every table in the psa and public schemas."""
    tables = q("select format('%I.%I', schemaname, tablename) from pg_tables where schemaname in ('psa', 'public') "
               "order by 1").split('\n')
    sql = ' union all '.join(f"select '{t}', count(*), md5(coalesce(string_agg(x::text, '|' order by x::text), '')) from {t} x"
                             for t in tables)
    return q(sql + ' order by 1')


@pytest.fixture(scope='module')
def db():
    subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)
    subprocess.run(['createdb', DB], check=True, capture_output=True)
    try:
        for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
            subprocess.run(['bash', os.path.join(ROOT, 'blueprint', script), '-d', DB], check=True, capture_output=True)
        yield
    finally:
        subprocess.run(['dropdb', '--if-exists', DB], capture_output=True)


def test_eac_for_three_seeded_projects_equals_the_hand_calculation(db):
    with open(HAND, newline='') as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3
    for row in rows:
        code = row['project']
        out = json.loads(as_person(manager(code), f"select forecast_eac('{project(code)}', date '{row['as_of']}')"))
        assert out['cost_basis'] == 'standard' and out['measure'] == 'hours', code
        got = {
            'actual_hours': out['actual']['hours'], 'actual_cost': out['actual']['cost'], 'actual_revenue': out['actual']['revenue'],
            'remaining_hours': out['remaining']['hours'], 'remaining_cost': out['remaining']['cost'],
            'remaining_revenue': out['remaining']['revenue'], 'eac_hours': out['eac']['hours'], 'eac_cost': out['eac']['cost'],
            'eac_revenue': out['eac']['revenue'], 'eac_margin_pct': out['eac']['margin_pct'],
            'budget_hours': out['budget']['hours'], 'eac_pct_of_budget': out['eac_pct_of_budget']}
        for k, v in got.items():
            assert float(v) == float(row[k]), (code, k, v, row[k])
        assert float(out['remaining']['unpriced_hours']) == 0 and float(out['threshold_pct']) == 90
    # Not their project and no billing role: refused.
    refused(session(q("select person_id from employment where worker_number = 'PSA-0001'"),
                    f"select forecast_eac('{project('PRJ-001')}')"), 'that you run or bill')


def test_a_person_swap_returns_margin_before_and_after_and_writes_nothing(db):
    pm, pid = manager('PRJ-001'), project('PRJ-001')
    senior = q("select id from project_role where name = 'Senior consultant'")
    change = json.dumps([{'swap': {'from': emp('PSA-0001'), 'to': emp('PSA-0021'), 'role': senior}}])
    as_person(pm, 'select 1')
    before = snapshot()
    out = json.loads(as_person(pm, f"select forecast_margin('{pid}', '{change}', date '2026-10-31')"))
    assert snapshot() == before, 'forecast_margin changed a table'
    assert out['writes_nothing'] is True and out['cost_basis'] == 'standard'
    assert float(out['before']['margin']) == 93300.00 and float(out['before']['margin_pct']) == 66.0
    # 225 planned hours move from Analyst (cost 32, bill 95) to Senior consultant (62, 170): cost +6750, revenue +16875.
    assert float(out['after']['cost']) == 48075.00 + 6750 and float(out['after']['revenue']) == 141375.00 + 16875
    assert float(out['margin_change']) == 10125.00
    assert out['changes'] == [{'swap': {'from': emp('PSA-0001'), 'to': emp('PSA-0021'), 'role': senior, 'weeks': 6}}]
    # An id the manager may not plan gets one answer, whether or not anyone holds it: nothing about who is employed.
    for other in ('00000000-0000-0000-0000-000000000001',):
        swap = json.dumps([{'swap': {'from': emp('PSA-0001'), 'to': other}}])
        refused(session(pm, f"select forecast_margin('{pid}', '{swap}', date '2026-10-31')"), 'a current worker you may plan')
    # Extending the plan two weeks repeats each assignment's last week: 2 x 93.75 hours more.
    ext = json.loads(as_person(pm, f"select forecast_margin('{pid}', '[{{\"extend\": {{\"weeks\": 2}}}}]', date '2026-10-31')"))
    assert float(ext['after']['remaining']['hours']) == 562.5 + 187.5 and float(ext['before']['hours']) == 1350
    assert snapshot() == before
    refused(session(pm, f"select forecast_margin('{pid}', '[{{\"swap\": {{\"from\": \"{emp('PSA-0003')}\", \"to\": \"{emp('PSA-0021')}\"}}}}]', "
                        f"date '2026-10-31')"), 'no planned hours')
    refused(session(pm, f"select forecast_margin('{pid}', '[{{\"rename\": {{}}}}]')"), 'use swap or extend')


def test_time_that_pushes_eac_over_the_threshold_alerts_once_per_crossing(db):
    pid, pm = project('PRJ-003'), manager('PRJ-003')
    now = json.loads(as_person(pm, f"select forecast_eac('{pid}')"))
    budget = float(now['budget']['hours'])
    # A threshold 25 hours above today's EAC: entries of 10 hours cross it on the third.
    threshold = round(100 * (float(now['eac']['hours']) + 25) / budget, 1)
    refused(session(q("select person_id from employment where worker_number = 'PSA-0001'"),
                    f"select set_forecast_threshold('{pid}', {threshold})"), 'manager or a billing admin')
    as_person(pm, f"select set_forecast_threshold('{pid}', {threshold})")
    assert crossings(pid) == 0
    w, role = emp('PSA-0047'), q("select id from project_role where name = 'Senior consultant'")

    def add(hours, rows=1):
        values = ', '.join(f"('{pid}', '{w}', '{role}', 'time', current_date, {hours}, {hours} * 62, 'GBP')" for _ in range(rows))
        q(f"insert into project_transaction (project_id, employment_id, project_role_id, source_type, txn_date, quantity, "
          f"cost_amount, currency) values {values}")

    add(10)
    add(10)
    assert crossings(pid) == 0
    add(10)
    assert crossings(pid) == 1
    add(10)
    add(10, rows=3)             # one statement, three entries
    assert crossings(pid) == 1, 'one event per crossing, not per entry'
    ev = json.loads(q(f"select payload from event_log where event_type = 'budget.threshold_crossed' and subject_id = '{pid}'"))
    assert ev['project']['code'] == 'PRJ-003' and float(ev['threshold_pct']) == threshold
    assert ev['measure'] == 'hours' and float(ev['eac_pct_of_budget']) >= threshold
    assert float(ev['eac']['hours']) == float(now['eac']['hours']) + 30
    lv = ev['largest_variance']
    assert lv['role'] == 'Senior consultant' and float(lv['variance_hours']) > 0 and float(lv['variance_cost']) == float(lv['variance_hours']) * 62
    assert 'PRJ-003' in ev['text'] and f'threshold {threshold}%' in ev['text'] and 'Senior consultant' in ev['text']
    assert q(f"select actor_service from event_log where event_type = 'budget.threshold_crossed' and subject_id = '{pid}'") == 'psa_forecast'
    # Back under the threshold re-arms it; crossing again is a second event.
    add(-80)
    assert q(f"select crossed from forecast_alert_state where project_id = '{pid}'") == 'f'
    add(80)
    assert crossings(pid) == 2
    # Other projects in the seed stay below the default 90%.
    assert int(q("select count(*) from event_log where event_type = 'budget.threshold_crossed'")) == 2
