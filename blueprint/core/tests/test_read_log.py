"""SEC-008 (core 0053): every read of someone else's compensation, bank, ID or special-category data is logged once
per statement, the weekly review flags what it should, and each employee sees (only) the reads of their own record.

Same setup as test_core.py: a Postgres reached through PGHOST and friends, skipped when PGHOST is not set.
"""
import hashlib
import json
import os
import subprocess
import uuid

import pytest

from test_core import CORE, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
TAG = uuid.uuid4().hex[:8]
APP = f'sec008_app_{TAG}'
SUBJECT, OTHER = 42, 43                 # two seeded people with base pay
HRA, SEC, PLAIN = 10, 11, 44            # given hr_admin (scope all), security_admin; an ordinary employee
LOGGED = ('compensation', 'bank', 'gov_id', 'special_category')


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
                           input=q, capture_output=True, text=True)
        if check and r.returncode:
            raise AssertionError(f'psql failed:\n{r.stdout}\n{r.stderr}')
        return r

    def val(self, q):
        return self.sql(q).stdout.strip()

    def session(self, n, q, read_only=False, **claims):
        auth = self.val(f"select auth_user_id from person where id = '{pid(n)}'")
        c = json.dumps({'sub': auth, **claims})
        return self.sql(f"""begin{' transaction read only' if read_only else ''}; set local session authorization {APP};
          set local role core_app; set local request.jwt.claims = '{c}';
          {q}
          commit;""", check=False)

    def ok(self, n, q, **kw):
        r = self.session(n, q, **kw)
        assert r.returncode == 0, r.stderr
        lines = r.stdout.strip().splitlines()
        return lines[-1] if lines else ''


@pytest.fixture(scope='module')
def db():
    d = DB(f'core_sec008_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {d.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', d.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', d.name)
        d.sql(f"""update person set auth_user_id = gen_random_uuid() where auth_user_id is null;
          create role {APP} login; grant core_app to {APP};
          insert into role_assignment (position_id, role_code, scope)
          select w.position_id, r, 'all' from worker_current w, unnest(array['hr_admin']) r where w.person_id = '{pid(HRA)}';
          insert into role_assignment (position_id, role_code, scope)
          select w.position_id, 'security_admin', 'all' from worker_current w where w.person_id = '{pid(SEC)}';
          insert into person_special_category (person_id, category, value, purpose)
          values ('{pid(SUBJECT)}', 'ethnicity', to_jsonb('x'::text), 'equality_monitoring');""")
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d.name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {APP}', check=False)


def logged(db, reader, subject, cls):
    return int(db.val(f"""select count(*) from read_log where reader_person_id = '{pid(reader)}'
                           and subject_person_id = '{pid(subject)}' and class = '{cls}'"""))


def pay_of(n):
    return f"""select c.amount from compensation c join employment e on e.id = c.employment_id
               where e.person_id = '{pid(n)}' and c.component = 'base' and upper_inf(c.recorded_during)"""


def test_a_salary_read_through_each_channel_is_logged_once_with_reader_class_and_purpose(db):
    before = logged(db, HRA, SUBJECT, 'compensation')
    # The table, an rpt view and a function a tool would call: each statement is one row, whatever it touches.
    for channel, q in [('ui', pay_of(SUBJECT) + ';'),
                       ('api', pay_of(SUBJECT) + ' union all ' + pay_of(SUBJECT) + ';'),
                       ('report', f"select annual_base_pay from rpt_comp_bands b join employment e on e.id = b.employment_id where e.person_id = '{pid(SUBJECT)}';"),
                       ('mcp', f"select annual_base_pay from rpt_headcount where person_id = '{pid(SUBJECT)}';")]:
        assert db.ok(HRA, q, purpose='pay review', channel=channel) != ''
        assert int(db.val(f"""select count(*) from read_log where reader_person_id = '{pid(HRA)}' and subject_person_id = '{pid(SUBJECT)}'
                               and class = 'compensation' and channel = '{channel}' and purpose = 'pay review' and flags = '{{}}'""")) == 1, channel
    assert logged(db, HRA, SUBJECT, 'compensation') == before + 4


def test_an_agents_read_names_the_agent_and_the_person(db):
    db.ok(HRA, pay_of(OTHER) + ';', via_agent='pay-helper', task='T-1', purpose='answer a question')
    assert db.val(f"""select via_agent || '|' || task || '|' || cardinality(flags) from read_log
                      where reader_person_id = '{pid(HRA)}' and subject_person_id = '{pid(OTHER)}' and via_agent is not null""") \
         == 'pay-helper|T-1|0'
    # Without a task or a purpose the read is flagged, not refused.
    db.ok(HRA, pay_of(OTHER) + ';', via_agent='pay-helper')
    assert db.val(f"""select flags from read_log where subject_person_id = '{pid(OTHER)}' and via_agent = 'pay-helper'
                      order by id desc limit 1""") == '{no_purpose,agent_without_task}'


def test_own_record_and_walled_reads_are_not_logged_and_a_read_only_transaction_is_refused(db):
    n = db.val('select count(*) from read_log')
    db.ok(SUBJECT, pay_of(SUBJECT) + ';')                                                     # one's own
    db.ok(HRA, f"select count(*) from person_special_category where person_id = '{pid(SUBJECT)}';", via_agent='x')   # walled: nothing read
    assert db.val('select count(*) from read_log') == n
    r = db.session(HRA, pay_of(SUBJECT) + ';', read_only=True, purpose='p')
    assert r.returncode != 0 and 'read-only' in r.stderr
    assert db.ok(SUBJECT, pay_of(SUBJECT) + ';', read_only=True) != ''                      # one's own still reads


def test_the_weekly_review_flags_a_burst_and_hr_admin_special_category_reads(db):
    db.ok(HRA, f"select count(*) from person_special_category where person_id = '{pid(SUBJECT)}';", purpose='case')
    db.ok(HRA, 'select 1;' + ''.join(f'{pay_of(SUBJECT + (i % 2))};' for i in range(200)), purpose='bulk')
    review = db.ok(SEC, "select string_agg(distinct flag, ',' order by flag) from read_review(current_date - 1, current_date) where reader_person_id = (select id from person where id = '%s');" % pid(HRA))
    assert {'compensation_burst', 'hr_admin_special_category', 'no_purpose', 'agent_without_task'} <= set(review.split(',')), review
    # Only security, privacy and the auditor run it; an ordinary employee and an agent are refused.
    assert db.session(PLAIN, 'select * from read_review();').returncode != 0
    assert db.session(SEC, 'select * from read_review();', via_agent='x').returncode != 0


def test_an_employee_sees_reads_of_their_own_record_only_and_can_query_one(db):
    mine = db.ok(SUBJECT, "select count(*) from me_read_log() where class = 'compensation';")
    assert int(mine) >= 4
    assert db.ok(PLAIN, "select count(*) from me_read_log();") == \
        db.val(f"select count(*) from read_log where subject_person_id = '{pid(PLAIN)}' and at >= current_date - 90")
    # Nobody reads the log directly; the employee's view is their own reads only.
    assert db.session(SUBJECT, 'select count(*) from read_log;').returncode != 0
    one = db.ok(SUBJECT, 'select id from me_read_log() limit 1;')
    assert db.ok(SUBJECT, f"select me_read_query({one}, 'Why was my pay read?') > 0;") == 't'
    assert db.val(f"select count(*) from event_log where event_type = 'person.read_queried' and subject_id = '{pid(SUBJECT)}'") == '1'
    assert db.session(PLAIN, f"select me_read_query({one}, 'not mine');").returncode != 0
    assert db.session(SUBJECT, f"select me_read_query({one}, 'x');", via_agent='a').returncode != 0
    # The log is append-only, even for its owner.
    assert db.sql('delete from read_log;', check=False).returncode != 0


def test_every_read_policy_of_a_logged_class_calls_the_logger_once(db):
    bad = db.val(f"""select string_agg(pol.tablename || '.' || pol.policyname, ', ')
      from pg_policies pol join sensitivity_register r on r.table_name = pol.tablename
      where pol.schemaname = current_schema() and pol.cmd = 'SELECT' and 'core_app' = any (pol.roles)
        and r.class in {LOGGED}
        and (length(pol.qual) - length(replace(pol.qual, 'core_note_read', ''))) / length('core_note_read') <> 1""")
    assert bad == '', bad
    assert int(db.val(f"""select count(*) from pg_policies pol join sensitivity_register r on r.table_name = pol.tablename
      where pol.schemaname = current_schema() and pol.cmd = 'SELECT' and r.class in {LOGGED}""")) >= 7
