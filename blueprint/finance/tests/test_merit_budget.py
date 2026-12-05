"""HR-012 / FIN-014: fin_merit_budget, the merit budget Finance gives core's merit_budget_hook.

Position-budget headroom of an org: the budgeted cost of its positions from the effective date's period to year end
(latest version), less the current base pay of the people in them, scaled to a year. Reuses the FIN-007 fixture
(DEMO-US, USD; ctrl is a finance controller who may not read pay). Here acct is made an HR partner over the whole
company org and buyer one over the six-person team only. Needs PGHOST.
"""
import json
import uuid

import pytest

from test_subledger_posting import CO, db, pid  # noqa: F401  (db is a fixture)

COMPANY_ORG = '5eed0000-0000-4000-8000-0000000000b1'
TEAM = '5eed0000-0000-4000-8000-0000000000e1'   # six people: big enough to show to anyone with the budget
PAIR = '5eed0000-0000-4000-8000-0000000000e2'   # two people: a small cell


@pytest.fixture(scope='module')
def mb(db):
    db.run(f"""insert into org_unit (id, org_type, code, name, parent_id) values
                 ('{TEAM}', 'supervisory', 'SUP-MB-TEAM', 'Merit team', '{COMPANY_ORG}'),
                 ('{PAIR}', 'supervisory', 'SUP-MB-PAIR', 'Merit pair', '{COMPANY_ORG}')""")
    for i in range(8):
        e, org = str(uuid.uuid4()), TEAM if i < 6 else PAIR
        db.run(f"""
          insert into person (id, public_id, preferred_name, legal_name) values ('{e}', 'P-MB-{i}', 'MB {i}', '{{"given":"MB"}}');
          insert into employment (id, person_id, worker_number, worker_type, status, hire_date)
            values ('{e}', '{e}', 'W-MB-{i}', 'employee', 'active', '2024-01-01');
          insert into position (id, public_id, status, supervisory_org_id, valid_during)
            values ('{e}', 'POS-MB-{i}', 'filled', '{org}', daterange('2024-01-01', null));
          with ev as (insert into event_log (event_type, subject_type, subject_id, actor_service)
                      values ('worker.hired', 'employment', '{e}', 'seed') returning id)
          , a as (insert into assignment (employment_id, position_id, supervisory_org_id, valid_during, event_id)
                  select '{e}', '{e}', '{org}', daterange('2024-01-01', null), ev.id from ev)
          , o as (insert into org_assignment (employment_id, org_unit_id, org_type, valid_during, event_id)
                  select '{e}', '{org}', 'supervisory', daterange('2024-01-01', null), ev.id from ev)
          insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
            select '{e}', 'base', 12000, 'USD', 'annual', daterange('2024-01-01', null), ev.id from ev;""")
    # A vacant position in the team with a budget: it must not count as headroom.
    db.run(f"insert into position (public_id, status, supervisory_org_id, valid_during) values ('POS-MB-VAC', 'open', '{TEAM}', daterange('2024-01-01', null))")
    db.run(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id) values
                 ('{pid('acct')}', 'hr_partner', 'org_subtree', '{COMPANY_ORG}'), ('{pid('buyer')}', 'hr_partner', 'org', '{TEAM}')""")
    # Test only: let the signed-in finance controller call it as core's merit_budget would on their behalf.
    db.run("grant execute on function fin_merit_budget(uuid, date, text) to core_app")
    return db


def set_position_budget(db, amount, reason='Merit plan'):
    lines = [{'position': f'POS-MB-{i}', 'period': p, 'cost_center': 'CC300', 'fte': 1, 'amount': amount}
             for i in range(8) for p in (11, 12)] + [
        {'position': 'POS-MB-VAC', 'period': p, 'cost_center': 'CC300', 'fte': 1, 'amount': 5000} for p in (11, 12)]
    p = {'company_code': 'DEMO-US', 'name': 'FY2026 merit positions', 'fiscal_year': 2026, 'kind': 'position',
         'reason': reason, 'lines': lines}
    r = db.as_person('ctrl', f"select fin_budget_set($j${json.dumps(p)}$j$::jsonb, false)")
    out = json.loads(r.stdout)
    assert not out.get('errors') and out['version'] >= 1, out


def headroom(db, org, ccy='USD', on='2026-11-01', who=None):
    q = f"select fin_merit_budget('{org}', '{on}', '{ccy}')"
    out = db.as_person(who, q).stdout.strip() if who else db.run(q)
    return None if out == '' else float(out)


def test_the_hook_is_registered_and_there_is_no_budget_without_one(mb):
    assert mb.run("select handler::text from merit_budget_hook") == 'fin_merit_budget(uuid,date,text)'
    assert headroom(mb, TEAM) is None
    assert mb.run(f"select source from merit_budget('{TEAM}', '2026-11-01', 'USD')").endswith('no budget for this org')


def test_headroom_is_the_position_budget_less_base_pay_to_year_end_per_year(mb):
    set_position_budget(mb, 1100)
    # November and December: 6 x 2 x 1100 budgeted, 6 x 12000 x 2/12 paid; 1200 over two months is 7200 a year.
    assert headroom(mb, TEAM) == 7200
    assert float(mb.run(f"select amount from merit_budget('{TEAM}', '2026-11-01', 'USD')")) == 7200
    # From December only one month is left: (6 x 1100 - 6 x 1000) x 12.
    assert headroom(mb, TEAM, on='2026-12-15') == 7200
    # The company org covers both teams: 8 people.
    assert headroom(mb, COMPANY_ORG) == 9600
    # The vacancy's 5000 a month is not merit headroom: the figures above leave it out.


def test_it_reads_the_latest_version(mb):
    set_position_budget(mb, 1150, reason='More room')
    assert headroom(mb, TEAM) == 6 * 150 * 12


def test_another_currency_is_null_not_converted(mb):
    assert headroom(mb, TEAM, ccy='GBP') is None


def test_it_is_null_unless_the_caller_may_read_everyone_s_pay(mb):
    # The controller may read nobody's pay: nothing, however many people.
    assert headroom(mb, TEAM, who='ctrl') is None and headroom(mb, PAIR, who='ctrl') is None
    # An HR partner over the company reads everyone: both figures.
    assert headroom(mb, TEAM, who='acct') == 6 * 150 * 12 and headroom(mb, COMPANY_ORG, who='acct') == 8 * 150 * 12


def test_a_parent_less_a_child_does_not_give_the_rest_s_pay(mb):
    # buyer reads the team's pay but not the pair's. With the team's figure and the company's, the difference would be
    # the pair's headroom and so their pay; the company's figure is therefore null for buyer.
    assert headroom(mb, TEAM, who='buyer') == 6 * 150 * 12
    assert headroom(mb, COMPANY_ORG, who='buyer') is None and headroom(mb, PAIR, who='buyer') is None


def test_through_core_merit_budget_it_stays_null_for_someone_who_may_not_read_the_pay(mb):
    # End to end: core's merit_budget (definer) runs the hook, which still judges the signed-in person.
    mb.run("grant execute on function merit_budget(uuid, date, text) to core_app")
    try:
        r = mb.as_person('ctrl', f"select coalesce(amount::text, 'null') || '|' || source from merit_budget('{PAIR}', '2026-11-01', 'USD')")
        assert r.stdout.strip().startswith('null|') and r.stdout.strip().endswith('no budget for this org')
        r = mb.as_person('acct', f"select amount from merit_budget('{TEAM}', '2026-11-01', 'USD')")
        assert float(r.stdout.strip()) == 6 * 150 * 12
    finally:
        mb.run("revoke execute on function merit_budget(uuid, date, text) from core_app")


def test_only_core_calls_it(mb):
    mb.run("revoke execute on function fin_merit_budget(uuid, date, text) from core_app")
    r = mb.as_person('ctrl', f"select fin_merit_budget('{TEAM}', '2026-11-01', 'USD')", check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr
