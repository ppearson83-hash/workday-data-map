"""HR-029 (migration 0054): an HR admin sets up only the teams and positions in their scope.

Seed people as in test_hire_and_change_job.py: SUP-018 and SUP-019 sit under SUP-006, SUP-020 under SUP-007, and
SUP-006 and SUP-007 under SUP-002. Person 2 is an HR admin with scope all, person 22 an HR admin for SUP-018 and
below, person 23 an HR admin for SUP-002 and below, person 24 an HR admin for SUP-018 itself (scope org), and person 25
an HR admin for SUP-018 itself and for SUP-007 and below.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_scoped_org_admin.py -q
"""
import os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, pid, uid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def sup(n):
    return uid('sup', n)


@pytest.fixture(scope='module')
def w():
    name = f'core_hr029_{uuid.uuid4().hex[:10]}'
    login = f'hr029_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        roles = [(2, 'all', 'null'), (22, 'org_subtree', f"'{sup(18)}'"), (23, 'org_subtree', f"'{sup(2)}'"),
                 (24, 'org', f"'{sup(18)}'"), (25, 'org', f"'{sup(18)}'"), (25, 'org_subtree', f"'{sup(7)}'")]
        w.sql(f"update person set auth_user_id = gen_random_uuid(); create role {login} login; grant core_app to {login};"
              + ''.join(f"""
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'hr_admin', '{scope}', {org} from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(n)}' and upper_inf(a.recorded_during) and a.valid_during @> current_date;"""
                        for n, scope, org in roles))
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def done(w, n, q):
    r = w.as_(n, q)
    assert r.returncode == 0, r.stderr


def name_of(w, org):
    return w.val(f"select name from org_unit where id = '{org}'")


def parent_of(w, org):
    return w.val(f"select parent_id from org_unit where id = '{org}'")


def test_a_scoped_admin_changes_only_units_in_their_scope(w):
    before = name_of(w, sup(19))
    done(w, 22, f"update org_unit set name = 'Renamed 18' where id = '{sup(18)}';")
    assert name_of(w, sup(18)) == 'Renamed 18'
    # Outside the branch the unit is not theirs to change: nothing happens.
    done(w, 22, f"update org_unit set name = 'Renamed 19' where id = '{sup(19)}';")
    assert name_of(w, sup(19)) == before
    # An org-scoped admin has that unit only.
    done(w, 24, f"update org_unit set name = 'Again 18' where id = '{sup(18)}';")
    assert name_of(w, sup(18)) == 'Again 18'
    done(w, 24, f"update org_unit set name = 'Renamed 6' where id = '{sup(6)}';")
    assert name_of(w, sup(6)) != 'Renamed 6'


def test_a_unit_moves_only_under_a_parent_in_scope(w):
    r = w.as_(22, f"update org_unit set parent_id = '{sup(7)}' where id = '{sup(18)}';")
    assert r.returncode and 'row-level security' in r.stderr
    assert parent_of(w, sup(18)) == sup(6)
    # The SUP-002 admin covers both parents, so may move it, and move it back.
    done(w, 23, f"update org_unit set parent_id = '{sup(7)}' where id = '{sup(18)}';")
    assert parent_of(w, sup(18)) == sup(7)
    done(w, 23, f"update org_unit set parent_id = '{sup(6)}' where id = '{sup(18)}';")
    assert parent_of(w, sup(18)) == sup(6)
    # Moving a unit to the top of the tree takes scope all.
    r = w.as_(23, f"update org_unit set parent_id = null where id = '{sup(18)}';")
    assert r.returncode and 'row-level security' in r.stderr


def test_a_new_unit_goes_under_a_parent_in_scope(w):
    done(w, 22, f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-A', 'In scope', '{sup(18)}');")
    for n, parent in ((22, f"'{sup(19)}'"), (22, 'null'), (24, 'null'), (23, 'null')):
        r = w.as_(n, f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-{n}', 'x', {parent});")
        assert r.returncode and 'row-level security' in r.stderr, (n, parent)
    # A project team or any other top-level org needs scope all.
    done(w, 2, "insert into org_unit (org_type, code, name) values ('team', 'HR029-T', 'Project team');")
    # A person with no HR admin role adds nothing.
    r = w.as_(18, f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-M', 'x', '{sup(18)}');")
    assert r.returncode and 'row-level security' in r.stderr


def test_a_position_is_added_and_moved_within_scope(w):
    done(w, 22, f"insert into position (public_id, supervisory_org_id) values ('POS-HR029-A', '{sup(18)}');")
    r = w.as_(22, f"insert into position (public_id, supervisory_org_id) values ('POS-HR029-B', '{sup(19)}');")
    assert r.returncode and 'row-level security' in r.stderr
    # Moving it out of the branch is refused; a position outside is not theirs to change.
    r = w.as_(22, f"update position set supervisory_org_id = '{sup(19)}' where public_id = 'POS-HR029-A';")
    assert r.returncode and 'row-level security' in r.stderr
    done(w, 22, f"update position set fte = 0.5 where supervisory_org_id = '{sup(19)}';")
    assert w.val(f"select count(*) from position where supervisory_org_id = '{sup(19)}' and fte = 0.5") == '0'
    # Scope all moves it anywhere.
    done(w, 2, f"update position set supervisory_org_id = '{sup(19)}' where public_id = 'POS-HR029-A';")
    assert w.val("select supervisory_org_id from position where public_id = 'POS-HR029-A'") == sup(19)


def pos(w, n):
    return w.val(f"select position_id from assignment a join employment e on e.id = a.employment_id "
                 f"where e.person_id = '{pid(n)}' and upper_inf(a.recorded_during) and a.valid_during @> current_date")


def test_a_manager_seat_comes_from_a_team_in_scope(w):
    # Person 22's own seat is outside SUP-018: naming it as the team's manager would make them its approver.
    for q in (f"update org_unit set manager_position_id = '{pos(w, 22)}' where id = '{sup(18)}';",
              f"insert into org_unit (org_type, code, name, parent_id, manager_position_id) "
              f"values ('supervisory', 'HR029-S', 'x', '{sup(18)}', '{pos(w, 1)}');"):
        r = w.as_(22, q)
        assert r.returncode and 'row-level security' in r.stderr, q
    # A seat in the branch is fine, and so is keeping the one the team has.
    done(w, 22, f"insert into org_unit (org_type, code, name, parent_id, manager_position_id) "
                f"values ('supervisory', 'HR029-S2', 'x', '{sup(18)}', '{pos(w, 44)}');")
    done(w, 22, f"update org_unit set name = 'Seat kept' where id = '{sup(18)}';")


def test_a_scoped_admin_writes_teams_only(w):
    for typ in ('company', 'cost_center', 'location'):
        r = w.as_(22, f"insert into org_unit (org_type, code, name, parent_id) values ('{typ}', 'HR029-{typ}', 'x', '{sup(18)}');")
        assert r.returncode and 'row-level security' in r.stderr, typ
    r = w.as_(22, f"update org_unit set org_type = 'company' where id = '{sup(18)}';")
    assert r.returncode and 'row-level security' in r.stderr
    # Scope all still sets up companies and locations.
    done(w, 2, "insert into org_unit (org_type, code, name) values ('location', 'HR029-LOC', 'A site');")
    # A position gets no location or a location unit, not another team.
    done(w, 22, f"insert into position (public_id, supervisory_org_id) values ('POS-HR029-L', '{sup(18)}');")
    r = w.as_(22, f"update position set location_id = '{sup(19)}' where public_id = 'POS-HR029-L';")
    assert r.returncode and 'row-level security' in r.stderr
    done(w, 22, "update position set location_id = (select id from org_unit where code = 'HR029-LOC') where public_id = 'POS-HR029-L';")


def test_an_upsert_cannot_reach_outside_scope(w):
    r = w.as_(22, f"""insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'SUP-019', 'Taken', '{sup(18)}')
                     on conflict (org_type, code) do update set name = 'Taken';""")
    assert r.returncode
    assert name_of(w, sup(19)) != 'Taken'


def test_an_org_scoped_admin_adds_a_team_under_their_unit(w):
    done(w, 24, f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-O', 'Child', '{sup(18)}');")
    # The branch admin adds a parent and then its child, in two statements.
    done(w, 22, f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-P', 'Parent', '{sup(18)}');")
    done(w, 22, "insert into org_unit (org_type, code, name, parent_id) select 'supervisory', 'HR029-C', 'Child', id from org_unit where code = 'HR029-P';")


def test_moving_a_unit_needs_every_unit_below_it(w):
    # Person 25 covers SUP-018 (not its children) and the SUP-007 branch: moving SUP-018 there would hand them its child.
    w.sql(f"insert into org_unit (org_type, code, name, parent_id) values ('supervisory', 'HR029-KID', 'Kid', '{sup(18)}')")
    r = w.as_(25, f"update org_unit set parent_id = '{sup(20)}' where id = '{sup(18)}';")
    assert r.returncode and 'row-level security' in r.stderr
    assert parent_of(w, sup(18)) == sup(6)
    # HR-014's check counts the units below a moved one as touched too.
    sc = w.val(f"""select hr_reorg_create('HR029', current_date + 40) from (select set_config('request.jwt.claims',
                   json_build_object('sub', (select auth_user_id from person where id = '{pid(2)}'))::text, true)) x""")
    w.sql(f"""insert into hr_reorg_step (scenario_id, seq, kind, payload)
              values ('{sc}', 1, 'change_parent', '{{"org_unit_id": "{sup(6)}", "parent_id": "{sup(7)}"}}')""")
    assert w.val(f"select '{sup(18)}' = any(hr_reorg_orgs('{sc}'))") == 't'


def test_an_agent_writes_no_structure(w):
    r = w.session(pid(2), "insert into org_unit (org_type, code, name) values ('team', 'HR029-AG', 'x');", agent='hr-assistant')
    assert r.returncode and 'row-level security' in r.stderr
    r = w.session(pid(2), f"insert into position (public_id, supervisory_org_id) values ('POS-HR029-AG', '{sup(18)}');", agent='hr-assistant')
    assert r.returncode and 'row-level security' in r.stderr
    w.session(pid(2), "update position set status = 'closed' where public_id = 'POS-HR029-L';", agent='hr-assistant')
    assert w.val("select status from position where public_id = 'POS-HR029-L'") != 'closed'


def test_a_scoped_admin_keeps_a_teams_company(w):
    co = w.val("select id from org_unit where org_type = 'company' order by code limit 1")
    other = w.val(f"select id from org_unit where org_type = 'company' and id <> '{co}' order by code limit 1") or co
    cur = w.val(f"select company_id from org_unit where id = '{sup(18)}'")
    target = other if cur == co else co
    r = w.as_(22, f"update org_unit set company_id = '{target}' where id = '{sup(18)}';")
    assert r.returncode and 'row-level security' in r.stderr
    r = w.as_(22, f"insert into org_unit (org_type, code, name, parent_id, company_id) values ('supervisory', 'HR029-CO', 'x', '{sup(18)}', '{co}');")
    assert r.returncode and 'row-level security' in r.stderr
