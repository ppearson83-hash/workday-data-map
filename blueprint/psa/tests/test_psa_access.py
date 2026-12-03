"""SEC-030 slice 2 (PSA migration 0010): who reads the project tables, and cost only in the form a role allows.

Each case signs in as a person through core_app (and again as an agent acting for that person) against the core,
the PSA migrations and the demo seed. A project manager sees their projects and cost by role (banded or blended),
never one person's cost; a worker on a project sees the project and their own rows; payroll reads a person's cost
rate through v_worker_cost; someone outside sees nothing.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests/test_psa_access.py -q
"""
import json
import os
import subprocess
import uuid

import pytest


def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True,
                              timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = 'psa_access_test'
LOGIN = 'psa_access_login'
AGENT = 'leak-suite-agent'
COST_COLUMNS = [('worker_profile', 'cost_rate'), ('worker_profile', 'cost_currency'), ('resource_request', 'cost_rate'), ('project_transaction', 'cost_amount')]


def sh(*cmd, check=True, stdin=None):
    return subprocess.run(cmd, capture_output=True, text=True, check=check, input=stdin)


def owner(sql):
    r = sh('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', '-', check=False,
           stdin='set search_path = psa, public;\n' + sql)
    if r.returncode:
        raise AssertionError(r.stderr)
    return r.stdout.strip()


def as_person(person, sql, agent=None):
    """Run sql signed in as person through core_app; returns (ok, last line or error)."""
    auth = owner(f"select auth_user_id from person where id = '{person}'")
    claims = json.dumps({'sub': auth, **({'via_agent': agent} if agent else {})})
    r = sh('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', '-', check=False,
           stdin=f"""begin; set local search_path = psa, public; set local role {LOGIN};
set local request.jwt.claims = '{claims}';
{sql}
rollback;""")
    if r.returncode:
        return False, r.stderr
    return True, (r.stdout.strip().splitlines() or [''])[-1]


def count(person, sql, agent=None):
    ok, out = as_person(person, f'select count(*) from ({sql}) x;', agent)
    assert ok, out
    return int(out)


@pytest.fixture(scope='module')
def w():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    sh('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {LOGIN}', check=False)
    for script in ('core/migrate.sh', 'core/seed.sh', 'psa/migrate.sh', 'psa/seed.sh'):
        sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
    owner(f'create role {LOGIN} login; grant core_app to {LOGIN}; update person set auth_user_id = gen_random_uuid();')
    # The seed's resource manager also manages projects; drop it so each way in to a project is tested on its own.
    owner('delete from staffing_role')
    # The project with the most assignments, its manager, and three of its workers.
    proj = owner("""select p.id from project p order by (select count(*) from resource_assignment ra where ra.project_id = p.id) desc,
      p.id limit 1""")
    pm = owner(f"select manager_person_id from project where id = '{proj}'")
    assert owner(f"""select count(*) from role_assignment ra join worker_current wc on wc.position_id = ra.position_id
      where wc.person_id = '{pm}' and ra.role_code = 'project_manager'""") == '0'
    workers = owner(f"""select string_agg(e.person_id::text, ' ' order by e.person_id) from (select distinct e.person_id
      from resource_assignment ra join employment e on e.id = ra.employment_id where ra.project_id = '{proj}'
        and e.person_id <> '{pm}') e""").split()
    assert len(workers) >= 3, workers
    on_it = set(owner(f"""select string_agg(distinct e.person_id::text, ' ') from resource_assignment ra
      join employment e on e.id = ra.employment_id where ra.project_id = '{proj}'""").split())
    # People not on the project, managing no project, no staffing role and no line over the workers.
    free = owner(f"""select string_agg(p.id::text, ' ' order by p.public_id) from person p
      where p.id not in (select person_id from staffing_role)
        and p.id <> '{pm}' and p.id not in (select e.person_id from resource_assignment ra join employment e on e.id = ra.employment_id
                                             where ra.project_id = '{proj}')
        and p.id not in (select manager_person_id from project where manager_person_id is not null)
        and exists (select 1 from worker_current wc where wc.person_id = p.id and wc.position_id is not null and wc.status = 'active')
        and not exists (select 1 from worker_current t join employment te on te.id = t.id
                        join worker_current m on m.id = t.manager_employment_id
                        where m.person_id = p.id and te.person_id in ({','.join(f"'{x}'" for x in workers)}))""").split()
    outsider, payroll, core_pm, rm, core_pm_sub, core_pm_all = free[:6]
    pos = lambda person: owner(f"select position_id from worker_current where person_id = '{person}' limit 1")
    org = owner(f"select org_unit_id from project where id = '{proj}'")
    above = owner(f"select coalesce(parent_id, id) from org_unit where id = '{org}'")
    owner(f"""insert into role_assignment (position_id, role_code, scope, org_unit_id) values
      ('{pos(payroll)}', 'payroll_admin', 'all', null), ('{pos(core_pm)}', 'project_manager', 'org', '{org}'),
      ('{pos(core_pm_sub)}', 'project_manager', 'org_subtree', '{above}'), ('{pos(core_pm_all)}', 'project_manager', 'all', null);
      insert into staffing_role (person_id, role) values ('{rm}', 'resource_manager');""")
    # Start the project with no booked time: PSA-003 turns the seed's approved time into transactions, so clear those
    # (and their append-only billable rows; both guards off for this throwaway database only) to count exactly what follows.
    owner(f"""alter table billable_transaction disable trigger trg_billable_transaction_guard;
      delete from billable_transaction where project_transaction_id in (select id from project_transaction where project_id = '{proj}');
      alter table billable_transaction enable trigger trg_billable_transaction_guard;
      alter table project_transaction disable trigger trg_project_transaction_append_only;
      delete from project_transaction where project_id = '{proj}';
      alter table project_transaction enable trigger trg_project_transaction_append_only;""")
    # Time booked to the project: three workers on one role, one on another (so the role costs must stay hidden).
    roles =owner("select string_agg(id::text, ' ' order by name) from project_role").split()
    emp = lambda person: owner(f"""select ra.employment_id from resource_assignment ra join employment e on e.id = ra.employment_id
      where ra.project_id = '{proj}' and e.person_id = '{person}' limit 1""")
    for i, person in enumerate(workers[:3]):
        owner(f"""insert into project_transaction (project_id, employment_id, project_role_id, source_type, txn_date, quantity, cost_amount, currency)
          values ('{proj}', '{emp(person)}', '{roles[0]}', 'time', current_date, 10, {100 * (i + 1)}, 'USD')""")
    owner(f"""insert into project_transaction (project_id, employment_id, project_role_id, source_type, txn_date, quantity, cost_amount, currency)
      values ('{proj}', '{emp(workers[0])}', '{roles[1]}', 'time', current_date, 5, 777, 'USD')""")
    yield dict(proj=proj, pm=pm, workers=workers, on_it=on_it, outsider=outsider, payroll=payroll, core_pm=core_pm,
               rm=rm, roles=roles, emp=emp, core_pm_sub=core_pm_sub, core_pm_all=core_pm_all)
    sh('dropdb', '--if-exists', DB)
    sh('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {LOGIN}', check=False)


@pytest.mark.parametrize('agent', [None, AGENT])
def test_who_reads_the_project(w, agent):
    p = w['proj']
    for who in ('pm', 'core_pm', 'core_pm_sub', 'core_pm_all', 'rm'):
        person = w[who]
        assert count(person, f"select 1 from project where id = '{p}'", agent) == 1, who
        assert count(person, f"select 1 from resource_assignment where project_id = '{p}'", agent) >= 3, who
        assert count(person, f"select 1 from project_transaction where project_id = '{p}'", agent) == 4, who
        assert count(person, f"select 1 from project_budget_line where project_id = '{p}'", agent) == \
            int(owner(f"select count(*) from project_budget_line where project_id = '{p}'")), who
    # A worker on the project: the project and their own rows only.
    me = w['workers'][1]
    assert count(me, f"select 1 from project where id = '{p}'", agent) == 1
    assert count(me, f"select 1 from project_task where project_id = '{p}'", agent) == \
        int(owner(f"select count(*) from project_task where project_id = '{p}'"))
    mine = int(owner(f"""select count(*) from resource_assignment ra join employment e on e.id = ra.employment_id
      where ra.project_id = '{p}' and e.person_id = '{me}'"""))
    assert count(me, f"select 1 from resource_assignment where project_id = '{p}'", agent) == mine
    assert count(me, f"select 1 from project_transaction where project_id = '{p}'", agent) == 1
    assert count(me, f"select 1 from resource_request where project_id = '{p}'", agent) == 0
    assert count(me, f"select 1 from project_budget_line where project_id = '{p}'", agent) == 0
    # Allocations: their own only, never a colleague's.
    alloc = lambda person: int(owner(f"""select count(*) from resource_allocation al join resource_assignment ra on ra.id = al.resource_assignment_id
      join employment e on e.id = ra.employment_id where ra.project_id = '{p}' and e.person_id = '{person}'"""))
    other = next(x for x in w['workers'] if x != me and alloc(x) > 0)
    assert count(me, f"""select 1 from resource_allocation al join resource_assignment ra on ra.id = al.resource_assignment_id
      where ra.project_id = '{p}'""", agent) == alloc(me)
    assert count(me, f"""select 1 from resource_allocation where resource_assignment_id in
      (select ra.id from resource_assignment ra join employment e on e.id = ra.employment_id where e.person_id = '{other}')""", agent) == 0
    # Someone with no tie to it, and payroll (no project role), see none of it.
    for who in ('outsider', 'payroll'):
        for t in ('project', 'project_phase', 'project_task', 'resource_request', 'resource_assignment',
                  'project_budget_line', 'project_transaction', 'resource_allocation'):
            col = 'id' if t == 'project' else ('resource_assignment_id' if t == 'resource_allocation' else 'project_id')
            where = f"{col} = '{p}'" if t != 'resource_allocation' else \
                f"{col} in (select id from resource_assignment where project_id = '{p}')"
            assert count(w[who], f'select 1 from {t} where {where}', agent) == 0, (who, t)


@pytest.mark.parametrize('agent', [None, AGENT])
def test_no_one_selects_a_cost_column_directly(w, agent):
    for who in ('pm', 'core_pm', 'core_pm_all', 'rm', 'payroll', 'outsider'):
        for table, col in COST_COLUMNS:
            ok, err = as_person(w[who], f'select {col} from {table} limit 1;', agent)
            assert not ok and 'permission denied' in err, (who, table)
    # A view that sums the cost as the caller fails closed.
    ok, err = as_person(w['pm'], 'select actual_cost from v_project_actuals limit 1;', agent)
    assert not ok and 'permission denied' in err, err
    # The other columns still read.
    ok, out = as_person(w['pm'], f"select count(project_role_id) from project_transaction where project_id = '{w['proj']}';", agent)
    assert ok and out == '4', out


@pytest.mark.parametrize('agent', [None, AGENT])
def test_project_cost_is_at_standard_never_actual(w, agent):
    p = w['proj']
    band = {r: float(owner(f"select default_cost_rate from project_role where id = '{r}'")) for r in w['roles'][:2]}
    read = lambda: json.loads(as_person(w['pm'], f"""select json_agg(json_build_object('role', project_role_id, 'hours', hours,
        'people', people, 'cost', standard_cost, 'total', project_standard_cost)) from v_project_cost where project_id = '{p}';""", agent)[1])
    rows = {r['role']: r for r in read()}
    assert set(rows) == set(w['roles'][:2])
    assert rows[w['roles'][0]]['people'] == 3 and rows[w['roles'][1]]['people'] == 1
    expected = round(30 * band[w['roles'][0]], 2) + round(5 * band[w['roles'][1]], 2)
    assert all(abs(float(r['total']) - expected) < 0.005 for r in rows.values())
    # No column carries actual cost.
    ok, cols = as_person(w['pm'], "select string_agg(column_name, ',') from information_schema.columns where table_name = 'v_project_cost';")
    assert ok and not {'cost', 'cost_amount', 'blended_rate', 'project_total_cost'} & set(cols.split(','))
    # Differencing: a new 8-hour row moves the figure by 8 times the band, whatever that person's actual cost was.
    before = float(read()[0]['total'])
    owner(f"""insert into project_transaction (project_id, employment_id, project_role_id, source_type, txn_date, quantity, cost_amount, currency)
      values ('{p}', '{w['emp'](w['workers'][2])}', '{w['roles'][1]}', 'time', current_date, 8, 4321.99, 'USD')""")
    try:
        assert abs(float(read()[0]['total']) - before - round(13 * band[w['roles'][1]], 2) + round(5 * band[w['roles'][1]], 2)) < 0.005
    finally:
        # The ledger is append-only (PSA-006); this throwaway database lifts the guard to take the probe row back out.
        owner(f"""alter table project_transaction disable trigger trg_project_transaction_append_only;
          delete from project_transaction where project_id = '{p}' and cost_amount = 4321.99;
          alter table project_transaction enable trigger trg_project_transaction_append_only;""")
    # People who do not run the project get no rows.
    for who in ('outsider', 'payroll'):
        assert count(w[who], f"select 1 from v_project_cost where project_id = '{p}'", agent) == 0, who
    assert count(w['workers'][1], f"select 1 from v_project_cost where project_id = '{p}'", agent) == 0


@pytest.mark.parametrize('agent', [None, AGENT])
def test_one_persons_cost_rate_only_with_the_compensation_grant(w, agent):
    target = w['emp'](w['workers'][1])
    assert owner(f"select cost_rate is not null from worker_profile where employment_id = '{target}'") in ('t', '')
    has_profile = owner(f"select count(*) from worker_profile where employment_id = '{target}'") == '1'
    assert count(w['payroll'], f"select 1 from v_worker_cost where employment_id = '{target}'", agent) == int(has_profile)
    if has_profile:
        ok, got = as_person(w['payroll'], f"select cost_rate || ' ' || cost_currency from v_worker_cost where employment_id = '{target}';", agent)
        assert ok and got == owner(f"select cost_rate || ' ' || cost_currency from worker_profile where employment_id = '{target}'"), got
    assert count(w['workers'][1], f"select 1 from v_worker_cost where employment_id = '{target}'", agent) == int(has_profile)
    for who in ('pm', 'core_pm', 'rm', 'outsider'):
        assert count(w[who], f"select 1 from v_worker_cost where employment_id = '{target}'", agent) == 0, who
    # Payroll sees every worker's rate; the project manager sees only their own.
    total = int(owner('select count(*) from worker_profile'))
    assert count(w['payroll'], 'select 1 from v_worker_cost', agent) == total
    own = int(owner(f"""select count(*) from worker_profile wp join employment e on e.id = wp.employment_id where e.person_id = '{w['pm']}'"""))
    assert count(w['pm'], 'select 1 from v_worker_cost', agent) == own


def test_project_rows_are_not_written_directly(w):
    ok, out = as_person(w['pm'], f"with u as (update project set name = 'x' where id = '{w['proj']}' returning 1) select count(*) from u;")
    assert ok and out == '0', out   # no update policy: the update matches no row
    assert owner(f"select name from project where id = '{w['proj']}'") != 'x'
    ok, err = as_person(w['pm'], f"""insert into project_transaction (project_id, source_type, txn_date, currency)
      values ('{w['proj']}', 'ad_hoc', current_date, 'USD');""")
    assert not ok and 'row-level security' in err
    # Inserts that would widen access or plant a rate are refused; deletes match nothing.
    me = w['outsider']
    emp = owner(f"select id from employment where person_id = '{me}' limit 1")
    for sql in (f"insert into staffing_role (person_id, role) values ('{me}', 'resource_manager');",
                f"insert into worker_profile (employment_id) values ('{emp}') on conflict do nothing;",
                "insert into project_role (name) values ('leak');"):
        ok, err = as_person(me, sql)
        assert not ok and ('row-level security' in err or 'permission denied' in err), sql
    for t in ('project', 'project_transaction', 'resource_assignment', 'worker_profile', 'project_role'):
        ok, out = as_person(w['pm'], f"with d as (delete from {t} returning 1) select count(*) from d;")
        # The actuals ledger goes further (PSA-006): no session role may delete from it at all.
        assert (ok and out == '0') or (t == 'project_transaction' and 'permission denied' in out), (t, out)


def test_a_leaver_no_longer_reads_the_project(w):
    p, me = w['proj'], w['workers'][1]
    assert count(me, f"select 1 from project where id = '{p}'") == 1
    # As owner, inside the same rolled-back transaction: end every employment of theirs, then read as them.
    ok, out = as_person(me, f"""reset role;
alter table employment disable trigger user; alter table employment_status disable trigger user;
update employment set status = 'terminated' where person_id = '{me}';
update employment_status set status = 'terminated' where employment_id in (select id from employment where person_id = '{me}');
set local role {LOGIN};
select (select count(*) from worker_current where person_id = '{me}' and status = 'active') + 0;
select (select count(*) from project where id = '{p}') + (select count(*) from project_task where project_id = '{p}');""")
    assert ok and out == '0', out


def test_no_one_signed_in_sees_nothing(w):
    r = sh('psql', '-X', '-q', '-A', '-t', '-d', DB, '-f', '-', check=False,
           stdin=f"""begin; set local search_path = psa, public; set local role {LOGIN};
select (select count(*) from project) + (select count(*) from resource_assignment) + (select count(*) from v_project_cost)
     + (select count(*) from v_worker_cost) + (select count(*) from project_role); rollback;""")
    assert r.returncode == 0 and r.stdout.strip() == '0', r.stderr
