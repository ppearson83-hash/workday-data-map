"""HR-014 (migration 0049): a reorganisation drafted as a future-dated scenario, compared before and after, approved by
an HR partner then the CHRO, and committed as one batch of dated events; the org tree is dated.

Seed people as in test_hire_and_change_job.py: team SUP-018 (manager person 18, who reports to person 6) holds people
42-48; SUP-019 (manager 19) sits under SUP-006; persons 7 and 8 are HR partners for everyone, person 2 is an HR admin
with scope all (the CHRO), person 20 is an HR partner for SUP-018 only, person 22 an HR admin for SUP-018 only and person 23 an HR admin for
SUP-002 and below (not the CHRO: that takes scope all).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_reorg_scenario.py -q
"""
import datetime, json, os, subprocess, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import Hr, emp, next_month, pid, uid
from test_service_accounts import W as SvcW, out

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
D = next_month()
DAY_BEFORE = D - datetime.timedelta(days=1)


def sup(n):
    return uid('sup', n)


@pytest.fixture(scope='module')
def w():
    name = f'core_hr014_{uuid.uuid4().hex[:10]}'
    login = f'hr014_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Hr(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(7)}', '{pid(8)}') and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_admin', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(2)}' and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'hr_partner', 'org_subtree', '{sup(18)}' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(20)}' and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'hr_admin', 'org_subtree', '{sup(2)}' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(23)}' and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope, org_unit_id)
          select a.position_id, 'hr_admin', 'org_subtree', '{sup(18)}' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(22)}' and upper_inf(a.recorded_during);""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def q(s):
    return s.replace("'", "''")


def pos_of(w, n):
    return w.val(f"select position_id from assignment where employment_id = '{emp(n)}' and upper_inf(recorded_during) "
                 f"and valid_during @> current_date")


def create(w, n=7, name='Platform split', d=D):
    return w.ok(n, f"select hr_reorg_create('{q(name)}', '{d}');")


def step(w, n, sc, kind, payload):
    return w.ok(n, f"select hr_reorg_add_step('{sc}', '{kind}', '{q(json.dumps(payload))}'::jsonb);")


def compare(w, n, sc):
    return json.loads(w.ok(n, f"select hr_reorg_compare('{sc}');"))


def tree(w, on):
    return w.ok(7, f"select jsonb_agg(to_jsonb(t) order by t.code) from org_tree_as_of('{on}') t;")


def team_and_manager(w, n, on):
    return w.val(f"""select o.code || '/' || coalesce(m.person_id::text, '-') from assignment a join org_unit o on o.id = a.supervisory_org_id
                     left join employment m on m.id = a.manager_employment_id
                     where a.employment_id = '{emp(n)}' and upper_inf(a.recorded_during) and a.valid_during @> date '{on}'""")


def scenario(w, code='PLT'):
    """New unit under SUP-018 led by person 43's seat; people 44 and 45 move into it; SUP-019 moves under SUP-007."""
    sc = create(w)
    step(w, 7, sc, 'create_unit', {'code': code, 'name': f'Platform {code}', 'parent_id': sup(18),
                                    'manager_position_id': pos_of(w, 43)})
    new = w.val(f"select hr_reorg_new_unit_id('{sc}', '{code}')")
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(44), emp(45)], 'to_org_id': new})
    step(w, 7, sc, 'change_parent', {'org_unit_id': sup(19), 'parent_id': sup(7)})
    return sc, new


def discard(w, sc):
    r = w.as_(7, f"select hr_reorg_discard('{sc}');")
    assert r.returncode == 0, r.stderr


def counts(w):
    return w.val("select (select count(*) from event_log) || '/' || (select count(*) from assignment) || '/' || "
                 "(select count(*) from org_unit) || '/' || (select count(*) from org_parent_dated) || '/' || "
                 "(select count(*) from position_org)")


def test_the_dated_tree_matches_the_live_columns(w):
    assert json.loads(w.val("select hr_reorg_drift()"))['due'] == 0
    assert w.val("select count(*) from org_unit o where not exists (select 1 from org_parent_dated d where d.org_unit_id = o.id)") == '0'
    assert w.val("select count(*) from position p where not exists (select 1 from position_org d where d.position_id = p.id)") == '0'
    # Today's tree from the dated rows is the live tree.
    assert w.val("""select count(*) from org_tree_as_of(current_date) t join org_unit o on o.id = t.org_unit_id
                    where t.parent_id is distinct from o.parent_id""") == '0'


def test_drafting_and_comparing_write_only_the_scenario(w):
    before = counts(w)
    sc, new = scenario(w)
    c = compare(w, 7, sc)
    assert counts(w) == before
    people = {p['employment_id']: p for p in c['people']}
    assert set(people) == {emp(44), emp(45), emp(19)}
    assert people[emp(44)]['team_before'] == w.val(f"select name from org_unit where id = '{sup(18)}'")
    assert people[emp(44)]['team_after'] == 'Platform PLT'
    assert people[emp(44)]['changes'] == ['team', 'manager']
    assert people[emp(19)]['changes'] == ['manager']
    spans = {s['manager_employment_id']: (s['before'], s['after']) for s in c['spans']}
    assert spans[emp(43)] == (0, 2)
    assert spans[emp(18)][0] - spans[emp(18)][1] == 2
    assert spans[emp(6)][0] - 1 == spans[emp(6)][1] and spans[emp(7)][1] == spans[emp(7)][0] + 1
    units = {u['code']: u for u in c['units']}
    assert units['PLT']['new'] and units['PLT']['people_after'] == 2 and units['PLT']['people_before'] == 0
    assert units['SUP-019']['parent_after'] == w.val(f"select name from org_unit where id = '{sup(7)}'")
    assert c['summary']['people_moving_team'] == 2 and c['summary']['people_changing_manager'] == 3
    assert not c['blocked']
    # Each warning says why it matters and what to do.
    for x in c['warnings']:
        assert x['why_it_matters'] and x['next_step']
    discard(w, sc)


def test_only_hr_drafts_and_only_within_their_scope(w):
    r = w.as_(18, f"select hr_reorg_create('Mine', '{D}');")
    assert r.returncode and 'only HR partners and HR admins' in r.stderr
    sc = create(w, 20, 'Team 18 only')
    step(w, 20, sc, 'move_people', {'employment_ids': [emp(44)], 'to_org_id': sup(18)})
    r = w.as_(20, f"""select hr_reorg_add_step('{sc}', 'change_parent', '{q(json.dumps({"org_unit_id": sup(19), "parent_id": sup(7)}))}'::jsonb);""")
    assert r.returncode and 'outside your scope' in r.stderr
    # A manager cannot read someone else's scenario or its comparison.
    assert w.ok(18, f"select count(*) from hr_reorg_scenario where id = '{sc}';") == '0'
    r = w.as_(18, f"select hr_reorg_compare('{sc}');")
    assert r.returncode and 'no such scenario' in r.stderr
    # An org-scoped HR admin is held to their scope too, and does not see others' scenarios.
    sc2 = create(w, 22, 'Admin team 18 only')
    r = w.as_(22, f"""select hr_reorg_add_step('{sc2}', 'change_parent', '{q(json.dumps({"org_unit_id": sup(19), "parent_id": sup(7)}))}'::jsonb);""")
    assert r.returncode and 'outside your scope' in r.stderr
    assert w.ok(22, f"select count(*) from hr_reorg_scenario where id = '{sc}';") == '0'
    # A position named as a new unit's manager seat, or as people's new position, counts as touching its team.
    r = w.as_(20, f"""select hr_reorg_add_step('{sc}', 'create_unit', '{q(json.dumps({"code": "X20", "name": "X", "parent_id": sup(18), "manager_position_id": pos_of(w, 19)}))}'::jsonb);""")
    assert r.returncode and 'outside your scope' in r.stderr
    r = w.as_(20, f"""select hr_reorg_add_step('{sc}', 'move_people', '{q(json.dumps({"employment_ids": [emp(44)], "to_org_id": sup(18), "to_position_id": pos_of(w, 19)}))}'::jsonb);""")
    assert r.returncode and 'outside your scope' in r.stderr
    r = w.as_(7, "select hr_reorg_create('Past', current_date);")
    assert r.returncode and 'after today' in r.stderr


def test_a_loop_unknown_ids_and_a_closed_unit_with_people_block_the_submit(w):
    sc = create(w, 7, 'Bad')
    step(w, 7, sc, 'change_parent', {'org_unit_id': sup(6), 'parent_id': sup(18)})
    step(w, 7, sc, 'inactivate_unit', {'org_unit_id': sup(19)})
    step(w, 7, sc, 'move_people', {'employment_ids': [str(uuid.uuid4())], 'to_org_id': sup(18)})
    c = compare(w, 7, sc)
    ids = {x['rule_id'] for x in c['warnings'] if x['severity'] == 'error'}
    assert {'HR014-CYCLE', 'HR014-CLOSE-NOT-EMPTY', 'HR014-UNKNOWN'} <= ids and c['blocked']
    r = w.as_(7, f"select hr_reorg_submit('{sc}', 'test');")
    assert r.returncode and 'cannot submit' in r.stderr
    discard(w, sc)


def test_an_agent_compares_but_does_not_submit(w):
    sc, _ = scenario(w, 'AGT')
    r = w.session(pid(7), f"select hr_reorg_submit('{sc}', 'agent try');", agent='hr-assistant')
    assert r.returncode and 'not by an agent' in r.stderr
    discard(w, sc)


def test_submit_freezes_it_and_approval_commits_everything_on_the_date(w):
    before_tree = tree(w, DAY_BEFORE)
    today_tree = tree(w, TODAY)
    before_44 = team_and_manager(w, 44, DAY_BEFORE)
    sc, new = scenario(w)
    res = json.loads(w.ok(7, f"select hr_reorg_submit('{sc}', 'Split the platform team');"))
    inst = res['bp_instance_id']
    r = w.as_(7, f"""select hr_reorg_add_step('{sc}', 'move_people', '{q(json.dumps({"employment_ids": [emp(46)], "to_org_id": new}))}'::jsonb);""")
    assert r.returncode and 'frozen' in r.stderr
    # Someone else cannot start or post to the process around hr_reorg_submit.
    r = w.as_(7, "select inbox_start('reorganization', null, null, '{}');")
    assert r.returncode and 'hr_reorg_submit' in r.stderr
    # The HR partner reviews first (not the requester), then the CHRO.
    hp = w.task(inst, 'hr_partner_review')
    assert w.val(f"select assignee_person_id from bp_task where id = '{hp}'") == pid(8)
    assert w.val(f"select count(*) from bp_task where bp_instance_id = '{inst}' and step_key = 'chro_approval'") == '0'
    w.decide(8, hp)
    chro = w.task(inst, 'chro_approval')
    assert w.val(f"select assignee_person_id from bp_task where id = '{chro}'") == pid(2)
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'in_progress'
    w.decide(2, chro)
    assert w.val(f"select status from bp_instance where id = '{inst}'") == 'completed'
    assert w.val(f"select status from hr_reorg_scenario where id = '{sc}'") == 'committed'

    # AC4: the day before is unchanged; today too, because the date is still to come.
    assert tree(w, DAY_BEFORE) == before_tree
    assert tree(w, TODAY) == today_tree
    # Not announced before the date: an employee sees no future rows, no new unit and no future tree; HR does.
    for n, seen in ((42, '0'), (7, '1')):
        assert w.ok(n, "select count(*) from org_unit where code = 'PLT';") == seen
    assert w.ok(42, "select count(*) from org_parent_dated where lower(valid_during) > current_date;") == '0'
    assert w.ok(42, "select count(*) from position_org where lower(valid_during) > current_date;") == '0'
    assert w.ok(42, f"select count(*) from org_tree_as_of('{D}');") == '0'
    assert w.ok(42, f"select count(*) from hr_reorg_pending('{D}');") == '0'
    assert w.ok(7, f"select count(*) from hr_reorg_pending('{D}');") == '3'
    # A core_app login with no claims is not the owner: it gets nothing after today either.
    pw = uuid.uuid4().hex
    w.sql(f"alter role {w.login} password '{pw}'")
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-U', w.login, '-d', w.name, '-c', f"select count(*) from hr_reorg_pending('{D}')"],
                       capture_output=True, text=True, env={**os.environ, 'PGPASSWORD': pw})
    assert r.returncode == 0 and r.stdout.strip() == '0', r.stderr
    assert int(w.ok(7, "select count(*) from org_parent_dated where lower(valid_during) > current_date;")) >= 2
    assert team_and_manager(w, 44, DAY_BEFORE) == before_44
    after = {t['code']: t for t in json.loads(tree(w, D))}
    assert after['SUP-019']['parent_id'] == sup(7) and after['PLT']['parent_id'] == sup(18)
    assert team_and_manager(w, 44, D) == f'PLT/{pid(43)}'
    assert team_and_manager(w, 45, D) == f'PLT/{pid(43)}'
    assert team_and_manager(w, 19, D) == f'SUP-019/{pid(7)}'
    # One org.restructured, and a job.changed per person under it, each dated on the effective date.
    ev = w.val(f"select event_id from hr_reorg_scenario where id = '{sc}'")
    assert w.val(f"select event_type || '/' || effective_date from event_log where id = {ev}") == f'org.restructured/{D}'
    assert w.val(f"select count(*) from event_log where parent_event_id = {ev} and event_type = 'job.changed' and effective_date = '{D}'") == '3'
    # The projection still equals the fold of each person's events.
    for n in (44, 45, 19):
        assert w.val(f"select hr_rebuild('{emp(n)}')") == '0'
    # The live tree changes only on the date: the job applies it, and running it again changes nothing.
    assert w.val(f"select parent_id from org_unit where id = '{sup(19)}'") == sup(6)
    # SUP-019's parent, and the positions of 44 and 45, which move with them into the new team.
    assert w.val(f"select string_agg(kind, ',' order by kind) from hr_reorg_pending('{D}')") == 'org_parent,position_org,position_org'
    assert w.val(f"select hr_reorg_apply_due('{D}')") == '3'
    assert w.val(f"select hr_reorg_apply_due('{D}')") == '0'
    assert w.val(f"select parent_id from org_unit where id = '{sup(19)}'") == sup(6 + 1)
    # (Back to today's tree for the other tests: today's rows say SUP-006, so today's run puts it back.)
    assert json.loads(w.val("select hr_reorg_drift()"))['due'] == 3
    assert w.val("select hr_reorg_apply_due()") == '3'
    assert json.loads(w.val("select hr_reorg_drift()"))['due'] == 0


def test_a_direct_edit_splits_the_dated_row_and_a_scheduled_unit_refuses_one(w):
    w.sql(f"update org_unit set parent_id = '{sup(9)}' where id = '{sup(20)}'")
    rows = w.val(f"select string_agg(coalesce(p.code, '-') || '@' || lower(d.valid_during), ' ' order by lower(d.valid_during)) "
                 f"from org_parent_dated d left join org_unit p on p.id = d.parent_id where d.org_unit_id = '{sup(20)}'")
    assert rows.endswith(f'SUP-009@{TODAY}') and 'SUP-007@' in rows
    assert json.loads(w.val("select hr_reorg_drift()"))['due'] == 0
    w.sql(f"update org_unit set parent_id = '{sup(7)}' where id = '{sup(20)}'")
    # SUP-019 has a committed move from next month: a direct edit would contradict it.
    r = w.sql(f"update org_unit set parent_id = '{sup(8)}' where id = '{sup(19)}'", check=False)
    assert r.returncode and 'reorganisation scheduled' in r.stderr
    # Nor may an edit elsewhere make a loop with it: SUP-019 sits under SUP-007 from the date.
    r = w.sql(f"update org_unit set parent_id = '{sup(19)}' where id = '{sup(7)}'", check=False)
    assert r.returncode and 'make a loop' in r.stderr
    # A unit that opens later with no reorganisation behind it is edited in place.
    w.sql("insert into org_unit (org_type, code, name, parent_id, valid_during) "
          f"values ('supervisory', 'OPENS', 'Opens later', '{sup(20)}', daterange('{D}', null))")
    w.sql(f"update org_unit set parent_id = '{sup(21)}' where code = 'OPENS'")
    assert w.val("select string_agg(p.code || '@' || lower(d.valid_during), ' ') from org_parent_dated d join org_unit o on o.id = d.org_unit_id "
                 "join org_unit p on p.id = d.parent_id where o.code = 'OPENS'") == f'SUP-021@{D}'


def test_a_failure_at_commit_writes_nothing(w):
    sc, new = scenario(w, 'FAIL')
    inst = json.loads(w.ok(7, f"select hr_reorg_submit('{sc}', 'Will fail');"))['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_partner_review'))
    # Someone takes the code before the CHRO approves: the commit runs the checks again and refuses.
    w.sql("insert into org_unit (org_type, code, name, valid_during) values ('supervisory', 'FAIL', 'Taken', daterange(current_date, null))")
    before = counts(w)
    chro = w.task(inst, 'chro_approval')
    r = w.as_(2, f"select inbox_decide('{chro}', 'approved', null);")
    assert r.returncode and 'cannot commit' in r.stderr
    assert counts(w) == before
    assert w.val(f"select status from bp_task where id = '{chro}'") == 'open'
    assert w.val(f"select status from hr_reorg_scenario where id = '{sc}'") == 'submitted'
    # Denied: back to a draft that can be changed.
    w.decide(2, chro, 'denied')
    assert w.val(f"select status from hr_reorg_scenario where id = '{sc}'") == 'draft'
    discard(w, sc)


def test_a_later_planned_change_is_flagged(w):
    later = D + datetime.timedelta(days=20)
    w.sql(f"""create temp table cur as select * from assignment where employment_id = '{emp(47)}' and upper_inf(recorded_during)
                and valid_during @> current_date;
      update assignment set recorded_during = tstzrange(lower(recorded_during), now()) where id = (select id from cur);
      insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service)
      values ('test.later', 'employment', '{emp(47)}', '{later}', '{{}}', 'load');
      insert into assignment (employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id, time_type, fte,
                              location_id, valid_during, event_id)
      select employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id, time_type, fte, location_id,
             daterange(lower(valid_during), '{later}'), event_id from cur
      union all
      select employment_id, position_id, job_profile_id, supervisory_org_id, manager_employment_id, time_type, fte, location_id,
             daterange('{later}', upper(valid_during)), (select max(id) from event_log where event_type = 'test.later') from cur;""")
    sc = create(w, 7, 'Later')
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(47)], 'to_org_id': sup(19)})
    c = compare(w, 7, sc)
    assert [p['later_change'] for p in c['people'] if p['employment_id'] == emp(47)] == [True]
    assert 'HR014-LATER-CHANGE' in {x['rule_id'] for x in c['warnings']}
    r = w.as_(7, f"select hr_reorg_submit('{sc}', null);")
    assert r.returncode and 'give a reason' in r.stderr
    discard(w, sc)


def test_the_apply_job_runs_only_as_its_service_account(w):
    r = w.as_(2, "select hr_reorg_apply_job();")
    assert r.returncode
    job = f'svc_reorg_{uuid.uuid4().hex[:8]}'
    w.sql(f"create role {job} login; grant core_service to {job};")
    pos = w.val(f"select position_id from worker_current where person_id = '{pid(1)}'")
    w.sql(f"insert into role_assignment (position_id, role_code, scope, org_unit_id) values ('{pos}', 'security_admin', 'all', null)")
    s = SvcW(w.name, w.login, job)
    out(s.person(pid(1), f"""select core_register_service_account('reorg-apply', 'Daily reorganisation apply', '{pid(2)}',
      '{job}', array['job/apply_reorganisation'], array[]::text[], 1000, 0, current_date + 365, current_date + 90);"""))
    res = s.as_job("select hr_reorg_apply_job(current_date, true);")
    assert res.returncode == 0, res.stderr
    got = json.loads(res.stdout.strip().splitlines()[-1])
    assert got['ok'] and got['due'] == 0 and got['dry_run']
    assert w.val("select count(*) from event_log where event_type = 'svc.reorg-apply.reorg_apply_run'") == '1'
    for on in (D, TODAY - datetime.timedelta(days=1)):
        r = s.as_job(f"select hr_reorg_apply_job('{on}', false);")
        assert r.returncode and 'not today' in r.stderr
    w.sql(f"drop owned by {job}; drop role {job};", check=False)


def test_a_scoped_partner_fills_a_unit_they_create(w):
    sc = create(w, 20, 'New team in 18')
    step(w, 20, sc, 'create_unit', {'code': 'N20', 'name': 'New 20', 'parent_id': sup(18)})
    new = w.val(f"select hr_reorg_new_unit_id('{sc}', 'N20')")
    step(w, 20, sc, 'move_people', {'employment_ids': [emp(44)], 'to_org_id': new})
    assert not compare(w, 20, sc)['blocked']
    discard(w, sc)


def test_steps_out_of_order_and_positions_that_do_not_fit_block_the_submit(w):
    sc = create(w, 7, 'Order')
    new = w.val(f"select hr_reorg_new_unit_id('{sc}', 'ORD')")
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(46)], 'to_org_id': new})
    step(w, 7, sc, 'create_unit', {'code': 'ORD', 'name': 'Ordered', 'parent_id': sup(18)})
    # 44 into 43's seat (held), and into their own seat in another team (the seat stays in SUP-018).
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(44)], 'to_org_id': sup(18), 'to_position_id': pos_of(w, 43)})
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(45)], 'to_org_id': sup(19), 'to_position_id': pos_of(w, 45)})
    c = compare(w, 7, sc)
    errs = {(x['rule_id'], x['message'].split(' ')[1]) for x in c['warnings'] if x['severity'] == 'error'}
    assert {('HR014-ORDER', '1'), ('HR014-POSITION-FILLED', '3'), ('HR014-POSITION-TEAM', '4')} <= errs
    assert ('HR014-POSITION-FILLED', '4') not in errs and c['blocked']
    discard(w, sc)


def test_the_reader_sees_only_the_people_they_may_see(w):
    # 46 and 48 (SUP-018, in person 20's scope) move; SUP-021's manager (outside it) gets a new manager.
    sc = create(w, 7, 'Hidden')
    step(w, 7, sc, 'create_unit', {'code': 'HID', 'name': 'Hidden', 'parent_id': sup(18), 'manager_position_id': pos_of(w, 42)})
    new = w.val(f"select hr_reorg_new_unit_id('{sc}', 'HID')")
    step(w, 7, sc, 'move_people', {'employment_ids': [emp(46), emp(48)], 'to_org_id': new})
    step(w, 7, sc, 'change_parent', {'org_unit_id': sup(21), 'parent_id': sup(6)})
    w.sql(f"update hr_reorg_scenario set created_by = '{pid(20)}' where id = '{sc}'")
    c = compare(w, 20, sc)
    seen = [p for p in c['people'] if not p.get('hidden')]
    hidden = [p for p in c['people'] if p.get('hidden')]
    assert {p['employment_id'] for p in seen} == {emp(46), emp(48)}
    assert len(hidden) == 1 and set(hidden[0]) == {'hidden', 'changes'}
    assert c['summary']['people_changing_manager'] == 3
    w.sql(f"update hr_reorg_scenario set created_by = '{pid(7)}' where id = '{sc}'")
    discard(w, sc)


def test_a_unit_with_something_joining_later_cannot_close(w):
    w.sql("insert into org_unit (org_type, code, name, parent_id, valid_during) "
          f"values ('supervisory', 'EMPTY', 'Empty', '{sup(18)}', daterange(current_date, null))")
    empty = w.val("select id from org_unit where code = 'EMPTY'")
    later = D + datetime.timedelta(days=5)
    w.sql(f"select hr_reorg_set_parent('{sup(25)}', '{later}', '{empty}', null)")
    sc = create(w, 7, 'Close empty')
    step(w, 7, sc, 'inactivate_unit', {'org_unit_id': empty})
    assert 'HR014-CLOSE-NOT-EMPTY' in {x['rule_id'] for x in compare(w, 7, sc)['warnings']}
    discard(w, sc)
    w.sql(f"""delete from org_parent_dated where org_unit_id = '{sup(25)}' and lower(valid_during) = '{later}';
              update org_parent_dated set valid_during = daterange(lower(valid_during), null)
              where org_unit_id = '{sup(25)}' and upper(valid_during) = '{later}';""")


def test_an_approval_after_the_date_is_refused(w):
    sc, _ = scenario(w, 'LATE')
    inst = json.loads(w.ok(7, f"select hr_reorg_submit('{sc}', 'Late');"))['bp_instance_id']
    w.decide(8, w.task(inst, 'hr_partner_review'))
    w.sql(f"update hr_reorg_scenario set effective_date = current_date where id = '{sc}'")
    chro = w.task(inst, 'chro_approval')
    r = w.as_(2, f"select inbox_decide('{chro}', 'approved', null);")
    assert r.returncode and 'has passed' in r.stderr
    w.decide(2, chro, 'denied')
    assert w.val(f"select status from hr_reorg_scenario where id = '{sc}'") == 'draft'
    discard(w, sc)


def test_units_that_swap_places_apply_in_one_run(w):
    # SUP-024 sits under SUP-009: from the date, SUP-009 sits under SUP-024 and SUP-024 under SUP-003.
    w.sql(f"select hr_reorg_set_parent('{sup(24)}', '{D}', '{sup(3)}', null); "
          f"select hr_reorg_set_parent('{sup(9)}', '{D}', '{sup(24)}', null);")
    assert w.val(f"select hr_reorg_cycle_on('{D}')") == 'f'
    assert int(w.val(f"select hr_reorg_apply_due('{D}')")) >= 2
    assert w.val(f"select parent_id from org_unit where id = '{sup(9)}'") == sup(24)
    assert w.val(f"select parent_id from org_unit where id = '{sup(24)}'") == sup(3)
    assert int(w.val("select hr_reorg_apply_due()")) >= 2
    assert w.val(f"select parent_id from org_unit where id = '{sup(9)}'") == sup(3)
    assert json.loads(w.val("select hr_reorg_drift()"))['due'] == 0
