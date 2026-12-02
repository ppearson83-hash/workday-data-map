"""PSA-010: the worker-owned skills profile, against a fresh database with the core, PSA migrations and the demo seed.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/psa/tests -q
Skipped when no Postgres server answers (psql with the usual PG* settings); check_ownership.py --load treats a skip
as a failure, so CI cannot pass without running them.
"""
import csv
import os
import subprocess

import pytest



def _server_answers():
    try:
        return subprocess.run(['psql', '-X', '-q', '-d', 'postgres', '-c', 'select 1'], capture_output=True,
                              timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(not _server_answers(), reason='needs a Postgres server (psql could not connect)')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DB = 'psa_skills_test'
FORBIDDEN = {'compensation', 'bank', 'gov_id', 'statutory', 'special_category'}


def sh(*cmd, check=True):
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def q(sql, check=True):
    r = sh('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-c', 'set search_path = psa, public', '-c', sql,
           check=False)
    if check and r.returncode:
        raise AssertionError(r.stderr)
    return r


def val(sql):
    return q(sql).stdout.strip()


def uid(label, n):
    return f"md5('psa:{label}:{n}')::uuid"


@pytest.fixture(scope='module', autouse=True)
def db():
    sh('dropdb', '--if-exists', DB)
    sh('createdb', DB)
    for script in ('core/migrate.sh', 'psa/migrate.sh', 'psa/seed.sh'):
        sh('bash', os.path.join(ROOT, 'blueprint', script), '-d', DB)
    yield
    sh('dropdb', '--if-exists', DB)


def test_worker_edits_own_skills_and_each_change_is_an_event():
    me, my_job = uid('person', 1), uid('employment', 1)
    r = q(f"select set_skill({me}, {my_job}, 'Workday Prism', 2::smallint)", check=False)
    assert r.returncode and 'unknown skill' in r.stderr                      # workers can't grow the skill list
    q(f"select set_skill({uid('person', 55)}, {uid('employment', 60)}, 'Workday Prism', 1::smallint)")  # a resource manager can
    before = int(val(f"select count(*) from event_log where subject_id = {my_job} and event_type like 'skill.%'"))
    q(f"select set_skill({me}, {my_job}, 'workday prism ', 2::smallint)")    # matches the list ignoring case
    q(f"select set_skill({me}, {my_job}, 'Workday Prism', 3::smallint)")
    assert val(f"select proficiency || ' ' || source from worker_skill w join skill s on s.id = w.skill_id "
               f"where w.employment_id = {my_job} and s.name = 'Workday Prism'") == '3 self'
    q(f"select remove_skill({me}, {my_job}, 'Workday Prism')")
    events = val(f"select string_agg(event_type, ',' order by id) from event_log where subject_id = {my_job} "
                 f"and event_type like 'skill.%' and payload->>'skill' = 'Workday Prism'")
    assert events == 'skill.added,skill.changed,skill.removed'
    assert int(val(f"select count(*) from event_log where subject_id = {my_job} and event_type like 'skill.%'")) == before + 3
    assert val(f"select actor_person_id = {me} from event_log where subject_id = {my_job} order by id desc limit 1") == 't'


def test_another_worker_cannot_edit_but_a_resource_manager_can():
    r = q(f"select set_skill({uid('person', 2)}, {uid('employment', 1)}, 'Testing', 5::smallint)", check=False)
    assert r.returncode and 'may not edit the skills' in r.stderr
    q(f"select set_skill({uid('person', 55)}, {uid('employment', 1)}, 'Testing', 4::smallint)")
    assert val(f"select source from worker_skill w join skill s on s.id = w.skill_id "
               f"where w.employment_id = {uid('employment', 1)} and s.name = 'Testing'") == 'manager'


def test_closing_a_project_suggests_skills_that_stay_pending_until_the_worker_accepts():
    project = uid('project', 2)
    held_before = val("select count(*) from worker_skill")
    r = q(f"select close_project({uid('person', 1)}, {project})", check=False)
    assert r.returncode and 'may not close' in r.stderr                      # only its manager or a resource manager
    made = int(val(f"select close_project({uid('person', 56)}, {project})"))
    assert made > 0
    events = val(f"select count(*) from event_log where subject_id = {project} and event_type = 'project.closed'")
    again = q(f"select close_project({uid('person', 56)}, {project})", check=False)
    assert again.returncode and 'already closed' in again.stderr
    assert val(f"select count(*) from event_log where subject_id = {project} and event_type = 'project.closed'") == events
    assert val(f"select count(*) from skill_suggestion where project_id = {project} and status <> 'pending'") == '0'
    assert val("select count(*) from worker_skill") == held_before          # nothing applied yet
    sid, worker = val(f"select s.id || '|' || e.person_id from skill_suggestion s join employment e on e.id = s.employment_id "
                      f"where s.project_id = {project} order by s.id limit 1").split('|')
    other = q(f"select decide_skill_suggestion({uid('person', 55)}, '{sid}', true)", check=False)
    assert other.returncode and 'only the worker' in other.stderr          # not even a resource manager
    q(f"select decide_skill_suggestion('{worker}', '{sid}', true)")
    assert val(f"select status from skill_suggestion where id = '{sid}'") == 'accepted'
    assert val(f"select w.source from worker_skill w join skill_suggestion s on s.employment_id = w.employment_id "
               f"and s.skill_id = w.skill_id where s.id = '{sid}'") == 'project_suggestion'
    assert 'You worked on PRJ-002' in val(f"select reason from skill_suggestion where id = '{sid}'")


def test_staffing_view_reads_no_compensation_bank_gov_id_or_special_category_column():
    with open(os.path.join(ROOT, 'security', 'sensitivity', 'register.csv'), newline='') as f:
        reg = {(r['area'], r['table'], r['column']): r['sensitivity_class'] for r in csv.DictReader(f)}
    used = [l.split('|') for l in val(
        "select table_schema, table_name, column_name from information_schema.view_column_usage "
        "where view_schema = 'psa' and view_name = 'v_staffing_profile'").splitlines()]
    assert len(used) >= 9
    classes = {}
    for schema, table, column in used:
        area = 'psa' if schema == 'psa' else 'core'
        assert (area, table, column) in reg, f'{schema}.{table}.{column} has no sensitivity class'
        classes[f'{table}.{column}'] = reg[(area, table, column)]
    bad = {k: v for k, v in classes.items() if v in FORBIDDEN}
    assert not bad, f'v_staffing_profile reads restricted columns: {bad}'
    cols = val("select string_agg(column_name, ',') from information_schema.columns "
               "where table_schema = 'psa' and table_name = 'v_staffing_profile'").split(',')
    assert not {'cost_rate', 'bio', 'reason', 'body'} & set(cols)


def test_a_worker_sees_every_ranking_they_were_in_and_why():
    person = val("select e.person_id from staffing_ranking r join employment e on e.id = r.employment_id "
                 "group by e.person_id order by count(*) desc, e.person_id limit 1")
    expected = val(f"select count(*) from staffing_ranking r join employment e on e.id = r.employment_id "
                   f"where e.person_id = '{person}'")
    rows = val(f"select count(*), bool_and(skill_factor between 0 and 1 and availability_factor between 0 and 1 "
               f"and jsonb_array_length(factors->'skills') = 2) from my_rankings('{person}')")
    assert rows == f'{expected}|t'
    assert val(f"select count(*) from my_rankings({uid('person', 1)}) m "
               f"where not exists (select 1 from staffing_ranking r join employment e on e.id = r.employment_id "
               f"where e.person_id = {uid('person', 1)} and r.resource_request_id = m.resource_request_id)") == '0'


def test_application_role_cannot_call_the_actor_functions_yet():
    assert val("select bool_or(has_function_privilege('core_app', p.oid, 'execute')) from pg_proc p "
               "where p.pronamespace = 'psa'::regnamespace and p.proname in "
               "('set_skill','remove_skill','close_project','decide_skill_suggestion','my_rankings','rank_resource_request')") == 'f'


def test_accepting_an_old_suggestion_never_lowers_a_level():
    project = uid('project', 3)
    q(f"select close_project({uid('person', 57)}, {project})")
    sid, worker, job, skill, level = val(
        f"select s.id || '|' || e.person_id || '|' || s.employment_id || '|' || k.name || '|' || s.proficiency "
        f"from skill_suggestion s join employment e on e.id = s.employment_id join skill k on k.id = s.skill_id "
        f"where s.project_id = {project} and s.status = 'pending' order by s.id limit 1").split('|')
    q(f"select set_skill('{worker}', '{job}', '{skill}', 5::smallint)")      # the worker has moved on since
    q(f"select decide_skill_suggestion('{worker}', '{sid}', true)")
    assert val(f"select proficiency || ' ' || source from worker_skill w join skill k on k.id = w.skill_id "
               f"where w.employment_id = '{job}' and k.name = '{skill}'") == '5 self'
    assert int(level) < 5


def test_ranking_checks_required_skills_and_can_rerun_in_one_transaction():
    req = val("select id from resource_request order by id limit 1")
    assert q(f"begin; select rank_resource_request('{req}'); select rank_resource_request('{req}'); commit;").returncode == 0
    bad = q(f"update resource_request set required_skills = '[{{\"skill\": \"Testing\", \"min\": 0}}]' where id = '{req}'; "
            f"select rank_resource_request('{req}')", check=False)
    assert bad.returncode and 'min level of 1 to 5' in bad.stderr
    missing = q(f"update resource_request set required_skills = '[{{\"skill\": \"Testing\"}}]' where id = '{req}'; "
                f"select rank_resource_request('{req}')", check=False)
    assert missing.returncode and 'min level of 1 to 5' in missing.stderr
