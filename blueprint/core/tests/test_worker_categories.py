"""HR-017 (migration 0041): categories of work of equal value as a versioned object, a dated job profile assignment
(one at any date), the job profile activation gate, and each employment's category as of a date.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_worker_categories.py -q
"""
import datetime, json, os, uuid
import pytest

from test_server_set_audit import CORE, W, run
from test_hire_and_change_job import pid

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TODAY = datetime.date.today()
ADMIN, OTHER = 2, 3
CRIT = {'skills': 'Degree-level specialist knowledge', 'effort': 'High mental effort',
        'responsibility': 'Own work products; no reports', 'working_conditions': 'Office or hybrid',
        'scoring_note': 'Scored 3/3/3/2'}


class T(W):
    def as_(self, n, q, agent=None):
        return self.session(pid(n), q, agent=agent)

    def js(self, n, q, agent=None):
        r = self.as_(n, q, agent)
        assert r.returncode == 0, r.stderr
        return json.loads(self.last(r))

    def category(self, n, code, eff, dry=False, crit=CRIT, name='Professional knowledge work'):
        return self.as_(n, f"select hr_worker_category_set('{code}', '{name}', '{json.dumps(crit)}', '{eff}', {str(dry).lower()});")

    def assign(self, n, profile, cat, eff, dry=False):
        return self.as_(n, f"select hr_job_profile_category_set('{profile}', '{cat}', '{eff}', {str(dry).lower()});")


@pytest.fixture(scope='module')
def t():
    name = f'core_hr017_{uuid.uuid4().hex[:10]}'
    login = f'hr017_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        t = T(name, login)
        t.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_admin', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id = '{pid(ADMIN)}' and upper_inf(a.recorded_during);""")
        yield t
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


def test_the_demo_data_is_complete_and_every_active_employment_has_one_category(t):
    assert t.val('select count(*) from hr_job_profiles_incomplete()') == '0'           # JA-01 has nothing to find
    assert t.val("""select count(*) from employment e where e.status in ('active', 'on_leave')
                    and (select count(*) from employment_category_as_of() x
                         where x.employment_id = e.id and x.category_code is not null) <> 1""") == '0'
    row = t.val("select string_agg(skills || '|' || effort || '|' || responsibility || '|' || working_conditions || '|' || approved_by, ',') from worker_category where code = 'PROF'")
    assert row.count('|') == 4 and row.endswith(pid(1))


def test_activating_an_incomplete_profile_is_refused_naming_what_is_missing(t):
    r = t.as_(ADMIN, "insert into job_profile (code, title, job_family, active) values ('NEW1', 'New role', 'Ops', true);")
    assert r.returncode and 'cannot be active without: management level, pay grade, category' in r.stderr
    r = t.as_(ADMIN, "update job_profile set pay_grade = null where code = 'ENG';")
    assert r.returncode and 'job profile ENG cannot be active without: pay grade' in r.stderr
    # An inactive profile may be incomplete; activating it once complete, category included, in one transaction works.
    assert t.as_(ADMIN, "insert into job_profile (code, title, active) values ('NEW2', 'Another role', false);").returncode == 0
    r = t.as_(ADMIN, "update job_profile set active = true where code = 'NEW2';")
    assert r.returncode and 'job family, management level, pay grade, category' in r.stderr
    r = t.as_(ADMIN, f"""update job_profile set job_family = 'Operations', management_level = 'individual_contributor', pay_grade = 'G1'
                         where code = 'NEW2'; select hr_job_profile_category_set('NEW2', 'OPER', '{TODAY}', false);
                         update job_profile set active = true where code = 'NEW2';""")
    assert r.returncode == 0, r.stderr
    assert t.val('select count(*) from hr_job_profiles_incomplete()') == '0'


def test_a_load_may_bring_incomplete_profiles_and_the_check_lists_them(t):
    # An owner load (as a migration from Workday) is not refused; hr_job_profiles_incomplete() reports it instead.
    t.sql("insert into job_profile (code, title) values ('LOADED', 'Loaded as is')")
    assert t.val("select code || ':' || array_to_string(missing, ',') from hr_job_profiles_incomplete()") \
        == 'LOADED:job family,management level,pay grade,category'
    t.sql("update job_profile set active = false where code = 'LOADED'")
    assert t.val('select count(*) from hr_job_profiles_incomplete()') == '0'


def test_a_profile_without_a_category_can_be_edited_but_not_emptied_or_activated(t):
    # As on an upgraded database: an active profile loaded with no category.
    t.sql("""insert into job_profile (code, title, job_family, management_level, pay_grade)
             values ('UPG', 'Upgraded role', 'Ops', 'individual_contributor', 'G1')""")
    assert t.as_(ADMIN, "update job_profile set title = 'Upgraded role 2', pay_grade = pay_grade where code = 'UPG';").returncode == 0
    r = t.as_(ADMIN, "update job_profile set job_family = null where code = 'UPG';")
    assert r.returncode and 'cannot be active without: job family' in r.stderr and 'category' not in r.stderr.split('without:')[1].split('\n')[0]
    t.sql("update job_profile set active = false where code = 'UPG'")
    r = t.as_(ADMIN, "update job_profile set active = true where code = 'UPG';")
    assert r.returncode and 'cannot be active without: category' in r.stderr


def test_the_checks_show_nothing_to_a_session_with_nobody_signed_in(t):
    r = t.sql(f"begin; set local role {t.login}; select count(*) from hr_job_profiles_incomplete(); select count(*) from employment_category_as_of(); commit;")
    assert r.stdout.split() == ['0', '0']


def test_one_category_per_profile_at_any_date(t):
    r = t.sql(f"""insert into job_profile_category (job_profile_id, category_code, event_id, valid_during)
                  select id, 'PROF', (select max(id) from event_log), daterange('{TODAY}', null) from job_profile where code = 'SPC'""",
              check=False)
    assert r.returncode and 'conflicting key value violates exclusion constraint' in r.stderr
    r = t.sql(f"""insert into worker_category (code, name, skills, effort, responsibility, working_conditions, approved_by, event_id, valid_during)
                  values ('PROF', 'Dup', 'abc', 'abc', 'abc', 'abc', '{pid(1)}', (select max(id) from event_log), daterange('{TODAY}', null))""",
              check=False)
    assert r.returncode and 'exclusion constraint' in r.stderr


def test_a_criteria_change_adds_a_version_through_an_event_and_keeps_the_old_one(t):
    eff = TODAY + datetime.timedelta(days=30)
    before = t.val("select id || '|' || effort from worker_category where code = 'PROF' and upper_inf(valid_during)")
    p = t.js(ADMIN, f"select hr_worker_category_set('PROF', 'Professional knowledge work', '{json.dumps({**CRIT, 'effort': 'Very high mental effort'})}', '{eff}', true);")
    assert p['dry_run'] and p['before']['effort'] == before.split('|')[1] and p['after']['effort'] == 'Very high mental effort'
    assert t.val("select count(*) from worker_category where code = 'PROF'") == '1'           # a preview writes nothing
    out = t.js(ADMIN, f"select hr_worker_category_set('PROF', 'Professional knowledge work', '{json.dumps({**CRIT, 'effort': 'Very high mental effort'})}', '{eff}', false);")
    assert out['closed_version_id'] == int(before.split('|')[0])
    assert t.val(f"select effort from worker_category where code = 'PROF' and valid_during @> '{TODAY}'::date") == before.split('|')[1]
    assert t.val(f"select effort || '|' || approved_by from worker_category where code = 'PROF' and valid_during @> '{eff}'::date") \
        == f'Very high mental effort|{pid(ADMIN)}'
    ev = t.val(f"select event_type || '|' || actor_person_id || '|' || effective_date from event_log where id = {out['event_id']}")
    assert ev == f'worker_category.changed|{pid(ADMIN)}|{eff}'
    # Every criterion is required, and a change cannot reach back before the open version.
    r = t.category(ADMIN, 'NEWCAT', TODAY, crit={k: v for k, v in CRIT.items() if k != 'working_conditions'})
    assert r.returncode and 'working conditions is missing' in r.stderr
    r = t.category(ADMIN, 'PROF', TODAY)
    assert r.returncode and 'a change takes effect after it' in r.stderr


def test_only_an_hr_admin_changes_categories_and_an_agent_only_previews(t):
    r = t.category(OTHER, 'NEWCAT', TODAY)
    assert r.returncode and 'set by an HR admin' in r.stderr
    r = t.as_(ADMIN, f"select hr_worker_category_set('NEWCAT', 'New', '{json.dumps(CRIT)}', '{TODAY}', false);", agent='claude-test-agent')
    assert r.returncode and 'draft_only' in r.stderr
    assert t.js(ADMIN, f"select hr_worker_category_set('NEWCAT', 'New', '{json.dumps(CRIT)}', '{TODAY}', true);", agent='claude-test-agent')['dry_run']
    for q in ("insert into worker_category (code) values ('X')", "update job_profile_category set category_code = 'EXEC'",
              "delete from worker_category"):
        r = t.as_(ADMIN, q + ';')
        assert r.returncode and 'permission denied' in r.stderr, q
    assert t.as_(OTHER, "select count(*) from worker_category;").returncode == 0                # anyone signed in reads


def test_the_as_of_view_shows_a_reassignment_either_side_of_its_date(t):
    eff = TODAY + datetime.timedelta(days=10)
    emp = t.val("select x.employment_id from employment_category_as_of() x where x.job_profile_code = 'SPC' order by 1 limit 1")
    t.category(ADMIN, 'SKILLED', TODAY + datetime.timedelta(days=1), name='Skilled operational work')
    out = t.js(ADMIN, f"select hr_job_profile_category_set('SPC', 'SKILLED', '{eff}', false);")
    assert t.val(f"select category_code from employment_category_as_of('{TODAY}') where employment_id = '{emp}'") == 'OPER'
    assert t.val(f"select category_code from employment_category_as_of('{eff}') where employment_id = '{emp}'") == 'SKILLED'
    assert t.val(f"select string_agg(category_code || ' ' || valid_during, ',' order by lower(valid_during)) from job_profile_category c join job_profile j on j.id = c.job_profile_id where j.code = 'SPC'") \
        == f"OPER [2015-01-01,{eff}),SKILLED [{eff},)"
    assert t.val(f"select event_type || '|' || (previous ->> 'category') from event_log where id = {out['event_id']}") == 'job_profile.category_changed|OPER'
    r = t.assign(ADMIN, 'SPC', 'GHOST', eff + datetime.timedelta(days=1))
    assert r.returncode and 'not in force' in r.stderr


def test_the_past_is_not_rewritten_and_a_preview_checks_what_the_change_would_check(t):
    yesterday = TODAY - datetime.timedelta(days=1)
    r = t.assign(ADMIN, 'ENG', 'OPER', yesterday)
    assert r.returncode and 'today or later' in r.stderr
    r = t.category(ADMIN, 'PROF', yesterday)
    assert r.returncode and 'today or later' in r.stderr
    r = t.category(ADMIN, 'bad code', TODAY, dry=True)
    assert r.returncode and 'capital letters' in r.stderr
    r = t.category(ADMIN, 'NEWCAT2', TODAY, dry=True, name='x')
    assert r.returncode and 'needs a name' in r.stderr
