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
    # The event names the read_query, not the person, so the reader's manager feed does not show it.
    assert db.val(f"""select count(*) from event_log where event_type = 'person.read_queried' and subject_type = 'read_query'
                      and actor_person_id = '{pid(SUBJECT)}'""") == '1'
    assert db.val("select count(*) from event_log where event_type = 'person.read_queried' and subject_type = 'person'") == '0'
    # The privacy officer's queue shows the question with the read; an employee may not open it.
    assert db.ok(SEC, f"select count(*) from read_queries() where read_log_id = {one} and note = 'Why was my pay read?';") == '1'
    assert db.session(PLAIN, 'select * from read_queries();').returncode != 0
    # Never through an agent.
    assert db.session(SUBJECT, 'select count(*) from me_read_log();', via_agent='a').returncode != 0
    assert db.session(PLAIN, f"select me_read_query({one}, 'not mine');").returncode != 0
    assert db.session(SUBJECT, f"select me_read_query({one}, 'x');", via_agent='a').returncode != 0
    # The log is append-only, even for its owner.
    assert db.sql('delete from read_log;', check=False).returncode != 0


ALLOWED_POLICIES = ('person_pronouns.person_pronouns_shown',)   # HR-025: pronouns a person chose to show colleagues


def test_every_read_policy_of_a_logged_class_calls_the_logger_once(db):
    bad = db.val(f"""select string_agg(pol.tablename || '.' || pol.policyname, ', ')
      from pg_policies pol join sensitivity_register r on r.table_name = pol.tablename
      where pol.schemaname = current_schema() and pol.cmd = 'SELECT' and 'core_app' = any (pol.roles)
        and r.class in {LOGGED} and pol.tablename || '.' || pol.policyname not in {ALLOWED_POLICIES + ('-',)}
        and (length(pol.qual) - length(replace(pol.qual, 'core_note_read', ''))) / length('core_note_read') <> 1""")
    assert bad == '', bad
    assert int(db.val(f"""select count(*) from pg_policies pol join sensitivity_register r on r.table_name = pol.tablename
      where pol.schemaname = current_schema() and pol.cmd = 'SELECT' and r.class in {LOGGED}""")) >= 7
    assert 'core_note_read_employment' in db.val("select qual from pg_policies where policyname = 'event_detail_read'")
    # The production gate's read_log check (SEC-014, core 0061) is the stricter form of this one: FOR ALL and TO
    # PUBLIC policies too, the 0053 shape exactly, and row security on for every logged table.
    assert db.val("select pass::text || ' ' || evidence from core_gate_checks() where check_name = 'read_log'").startswith('true')


# Definer functions open to core_app that touch a table of a logged class without calling the logger, and why.
REVIEWED = {
    'application_set_offer': 'HR-013: the recruiter records the offer; returns nothing',
    'requisition_set_pay_range': 'HR-013: refuses a range an offer already made would fall outside; returns nothing and names no amount',
    'core_subject_export': "SEC-011: a privacy officer's subject access export; writes its own read_log row for each logged class (the role holds no class grant, so core_note_read would refuse), test_subject_export.py",
    'core_erase': 'SEC-011: a privacy officer erases a person or a rejected candidate; returns counts, no personal data',
    'core_bank_erase': 'HR erases ended bank accounts; returns counts, no account data',
    'cutover_gate': "HR-015: names the cutover domain 'compensation'; reads only the cutover tables and load_batch_row, counts only",
    'me_bank_change': "the person's own bank change",
    'me_bank_change_cancel': "the person's own bank change",
    'me_bank_change_confirm': "the person's own bank change",
    'merit_cycle_open': 'HR-012: picks the lines from base pay; returns the cycle id, no pay',
    'merit_line_set': 'HR-012: writes a draft line; returns the row through merit_worksheet, which logs the read',
    'hr_pay_information_answer': 'HR-018: writes the HR answer to a pay information request; returns the event id, no pay',
    'hr_pay_information_request': 'HR-018: why a request went to HR, its category, due date and the published month-end category averages (the figures colleagues are given, each over at least 20 people and rounded to 1000); no individual pay',
    'me_pay_information_request': "HR-018: the person's own pay and statement; category averages are the published month-end figures, each over at least 20 people and rounded to 1000",
    'me_overview': "the person's own page (core_me_overview_full refuses anyone else's)",
    'person_cancel_bank_change': 'HR cancels a pending bank change; returns a count',
    'person_set_identity': 'writes an ID number; returns the event id',
    'person_set_pronouns': 'writes pronouns; returns the event id',
    'person_set_special_category': 'writes a special-category value; returns the event id',
    'read_review': "names the class 'compensation', reads only read_log",
    'rpt_aggregate': 'SEC-050: totals only, small cells suppressed; each call logged in aggregate_log, not per person',
}


def test_every_definer_function_that_reads_a_logged_table_for_core_app_logs_or_is_reviewed(db):
    rows = db.val(f"""with logged as (select table_name t from sensitivity_register where class in {LOGGED}
                                      union select 'event_detail')
      select string_agg(distinct p.proname, ',') from pg_proc p join pg_namespace n on n.oid = p.pronamespace
       join logged l on p.prosrc ~ ('\\m' || l.t || '\\M')
      where p.prosecdef and has_function_privilege('core_app', p.oid, 'EXECUTE') and n.nspname <> 'core_log'
        and p.prosrc not like '%core_note_read%'""")
    found = set(rows.split(',')) if rows else set()
    assert found <= set(REVIEWED), f'definer functions that read a logged class for core_app without logging: {sorted(found - set(REVIEWED))}'
    assert {'hr_timeline', 'person_detail_history', 'hr_correct'}.isdisjoint(found)


def test_definer_reads_and_event_detail_pay_are_logged(db):
    emp = db.val(f"select id from employment where person_id = '{pid(OTHER)}' limit 1")
    before = logged(db, HRA, OTHER, 'compensation')
    assert int(db.ok(HRA, f"select count(*) from hr_timeline('{emp}') where table_name = 'compensation';", purpose='p')) > 0
    assert logged(db, HRA, OTHER, 'compensation') == before + 1
    assert int(db.ok(HRA, f"select count(*) from event_detail where employment_id = '{emp}' and class = 'compensation';", purpose='p')) >= 0
    db.ok(HRA, f"select count(*) from event_detail where employment_id = '{emp}';", purpose='p')
    n = int(db.val(f"select count(*) from event_detail where employment_id = '{emp}' and class = 'compensation'"))
    assert n > 0, 'seed has no pay change detail for OTHER'
    assert logged(db, HRA, OTHER, 'compensation') == before + 1 + (2 if n else 0)
    # person_detail_history: someone else's ID history is a logged gov_id read.
    db.ok(HRA, f"select person_set_identity('{pid(OTHER)}', 'national_id', 'AB123456C', 'GB');", purpose='p')
    g = logged(db, HRA, OTHER, 'gov_id')
    db.ok(HRA, f"select count(*) from person_detail_history('{pid(OTHER)}');", purpose='p')
    has_id = int(db.val(f"select count(*) from person_identity_history where person_id = '{pid(OTHER)}'"))
    assert has_id > 0, 'no ID history for OTHER'
    assert logged(db, HRA, OTHER, 'gov_id') == g + (1 if has_id else 0)
    # Read-only, the definer read is refused like any other.
    assert db.session(HRA, f"select count(*) from hr_timeline('{emp}');", read_only=True).returncode != 0


def test_a_direct_call_cannot_forge_a_read_and_the_loggers_are_not_in_the_api_schema(db):
    n = db.val('select count(*) from read_log')
    assert db.ok(PLAIN, f"select core_log.core_note_read('{pid(SUBJECT)}', 'bank');") == 'f'
    assert db.val('select count(*) from read_log') == n
    assert db.val("select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.proname like '%note_read%' and n.nspname <> 'core_log'") == '0'
    assert db.session(PLAIN, f"select core_log.note_read('{pid(SUBJECT)}', 'bank', null);").returncode != 0


def test_pronouns_shown_to_colleagues_are_not_logged_and_read_in_a_read_only_transaction(db):
    db.sql(f"""set session authorization {APP}; set role core_app;
      set request.jwt.claims = '{{"sub": "{db.val(f"select auth_user_id from person where id = '{pid(OTHER)}'")}"}}';
      select person_set_pronouns('{pid(OTHER)}', 'they/them', false, true);""", check=False)
    shown = db.val(f"select count(*) from person_pronouns where person_id = '{pid(OTHER)}' and shown_to_colleagues")
    assert shown == '1', 'pronouns not set'
    n = db.val('select count(*) from read_log')
    got = db.ok(PLAIN, f"select count(*) from person_pronouns where person_id = '{pid(OTHER)}';", read_only=True)
    assert got == shown
    assert db.val('select count(*) from read_log') == n


def test_a_wide_statement_is_counted_and_flagged(db):
    db.ok(HRA, 'select count(*) from compensation;', purpose='bulk check')
    people = db.ok(SUBJECT, "select max(people) from me_read_log() where purpose = 'bulk check';")
    assert int(people) >= 50
    flags = db.ok(SEC, f"select string_agg(flag, ',') from read_review(current_date - 1, current_date) where reader_person_id = '{pid(HRA)}';")
    assert 'wide_statement' in flags.split(','), flags


def test_retention_purge_removes_only_old_unqueried_rows(db):
    db.sql(f"""insert into read_log (at, reader_person_id, subject_person_id, class, txid, statement_at)
               values (now() - interval '3 years', '{pid(HRA)}', '{pid(SUBJECT)}', 'bank', 1, now() - interval '3 years');""")
    total = int(db.val('select count(*) from read_log'))
    assert db.val('select read_log_purge();') == '1'
    assert int(db.val('select count(*) from read_log')) == total - 1
    assert db.sql("set core.read_log_purge = 'on'; delete from read_log;", check=False).returncode != 0
    assert db.session(SEC, 'select read_log_purge();').returncode != 0


def test_switching_claims_inside_one_statement_does_not_borrow_the_cache(db):
    hra = db.val(f"select auth_user_id from person where id = '{pid(HRA)}'")
    plain = db.val(f"select auth_user_id from person where id = '{pid(PLAIN)}'")
    r = db.sql(f"""begin; set local session authorization {APP}; set local role core_app;
      do $$ begin
        perform set_config('request.jwt.claims', '{{"sub": "{hra}", "purpose": "p"}}', true);
        if not core_log.core_note_read('{pid(OTHER)}', 'compensation') then raise exception 'hr_admin refused'; end if;
        perform set_config('request.jwt.claims', '{{"sub": "{plain}", "purpose": "p"}}', true);
        if core_log.core_note_read('{pid(OTHER)}', 'compensation') then raise exception 'cache borrowed'; end if;
      end $$;
      commit;""", check=False)
    assert r.returncode == 0, r.stderr
    assert logged(db, PLAIN, OTHER, 'compensation') == 0
