"""HR-010 slice 1 (migration 0074): the period payroll export, locked per version.

Seed and roles as test_correct_and_rescind.py: persons 7 to 10 are HR partners for everyone, 18 manages team 18
(people 42-48). Here person 12 is the payroll administrator over everyone and person 13 a payroll administrator over
one org only. The pay period used is March 2031 (fixed dates, all weekdays); the seed's own starter (March 2026) and
leaver (August 2026) check the control totals too.

The file itself is made by the integration engine. Here a stand-in writes the plan's records as they are (the `maker`
fixture), so these tests need nothing of the engine; engine/tests/test_payroll_export.py runs every test in this file
again with the real engine as the maker, and adds the checks of the file (schema, totals counted from its bytes,
byte-identical rerun).
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_payroll_export.py -q
"""
import datetime, hashlib, json, os, uuid
import pytest

from test_server_set_audit import CORE, run
from test_hire_and_change_job import emp, pid, uid
from test_correct_and_rescind import Fix

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
ADMIN, NARROW, AGENT = 12, 13, 'payroll-helper'
MONTH, FROM, TO = '2031-03-15', '2031-03-01', '2031-03-31'
REFUSED = 'whose payroll you may export'


class Pay(Fix):
    def plan(self, n=ADMIN, month=MONTH, agent=None):
        r = self.session(pid(n), f"select payroll_export_plan('{self.co}', '{month}');", agent=agent)
        assert r.returncode == 0, r.stderr
        return json.loads(self.last(r))

    def lock(self, plan, made, n=ADMIN, month=MONTH, agent=None):
        sha = f"'{made['file_sha256']}'" if made else 'null'
        size = made['file_bytes'] if made else 'null'
        return self.session(pid(n), f"select payroll_export_lock('{self.co}', '{month}', '{plan['export']['content_sha256']}', {sha}, {size});",
                            agent=agent)

    def record(self, n=ADMIN, month=MONTH, agent=None):
        r = self.session(pid(n), f"select payroll_export_record('{self.co}', '{month}');", agent=agent)
        assert r.returncode == 0, r.stderr
        return json.loads(self.last(r))

    def keys(self):
        return self.val("select count(*) from payroll_export_key")

    def versions(self):
        return self.val("select count(*) || '/' || (select count(*) from payroll_export_line) || '/' || "
                        "(select count(*) from payroll_export) from payroll_export_version")

    def totals(self, d_from, d_to):
        """The control totals by an independent query over the people analytics functions (rpt_headcount_on,
        rpt_movements_between), as the owner: employees, starters, leavers, total annual base pay."""
        return self.val(f"""
          with left_early as (
            select m.employment_id, m.effective_date from rpt_movements_between('{d_from}', '{d_to}') m
            join employment e on e.id = m.employment_id and e.worker_type = 'employee'
            where m.movement = 'termination' and m.company_id = '{self.co}' and m.effective_date < '{d_to}'),
          at_end as (select employment_id, annual_base_pay from rpt_headcount_on('{d_to}')
                     where company_id = '{self.co}' and worker_type = 'employee')
          select (select count(*) from at_end) + (select count(*) from left_early) || ' ' ||
                 (select count(*) from rpt_movements_between('{d_from}', '{d_to}') m join employment e on e.id = m.employment_id
                  where m.movement = 'hire' and m.company_id = '{self.co}' and e.worker_type = 'employee') || ' ' ||
                 (select count(*) from rpt_movements_between('{d_from}', '{d_to}') m join employment e on e.id = m.employment_id
                  where m.movement = 'termination' and m.company_id = '{self.co}' and e.worker_type = 'employee') || ' ' ||
                 to_char(coalesce((select sum(annual_base_pay) from at_end), 0)
                         + coalesce((select sum(h.annual_base_pay) from left_early l
                                     cross join lateral rpt_headcount_on(l.effective_date) h
                                     where h.employment_id = l.employment_id), 0), 'FM9999999999990.00')""")

    def through(self, inst):
        """Approve every step of a process, each by the person it waits on."""
        for _ in range(6):
            tasks = self.val(f"select string_agg(id || ':' || assignee_person_id, ',') from bp_task where bp_instance_id = '{inst}' and status = 'open'")
            if not tasks:
                return
            for t in tasks.split(','):
                task, who = t.split(':')
                self.decide(next(k for k in range(1, 300) if pid(k) == who), task)
        raise AssertionError(f'process {inst} did not finish')

    def pay_change(self, n, d, amount):
        r = self.event(18, 'change_job', {'employment_id': emp(n), 'effective_date': d, 'pay': {'amount': amount}, 'reason': 'test'}, dry_run=False)
        self.through(r['bp_instance_id'])
        return int(self.val(f"select id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'job.changed'"))

    def starter(self, given, pos, company):
        inp = {'person': {'given': given, 'family': 'Example'}, 'position_id': uid('position', pos), 'hire_date': '2031-03-03',
               'worker_type': 'employee', 'pay': {'amount': 45000, 'currency': 'GBP', 'frequency': 'annual'},
               **({'company_id': company} if company else {})}
        r = self.event(7, 'hire', inp, dry_run=False)
        self.through(r['bp_instance_id'])
        ev, e_id = self.val(f"select id || ',' || subject_id from event_log where bp_instance_id = '{r['bp_instance_id']}' and event_type = 'worker.hired'").split(',')
        self.sql(f"insert into person_statutory (person_id, date_of_birth, legal_sex, source) select person_id, '1990-04-02', 'female', 'hr' from employment where id = '{e_id}'")
        return int(ev), e_id

    def fix(self, n, out):
        """Carry a correction or rescind through its pay review when it needs one (HR-032)."""
        if out.get('needs_approval'):
            self.through(out['bp_instance_id'])


def control(plan):
    c = plan['control']
    return f"{c['employee_count']} {c['starters']} {c['leavers']} {c['total_base_pay']}"


def stand_in(plan, folder, reissue=False):
    """In place of the engine: the plan's records written as they stand. Same records, same bytes."""
    path = os.path.join(folder, f"standin-v{plan['export']['version']}-{uuid.uuid4().hex[:6]}.json")
    data = json.dumps(plan['employees'], sort_keys=True).encode()
    open(path, 'wb').write(data)
    return {'file_sha256': hashlib.sha256(data).hexdigest(), 'file_bytes': len(data), 'path': path}


@pytest.fixture(scope='module')
def maker():
    return stand_in


@pytest.fixture(scope='module')
def w():
    name = f'core_hr010_{uuid.uuid4().hex[:10]}'
    login = f'hr010_login_{uuid.uuid4().hex[:8]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run(os.path.join(CORE, 'seed.sh'), '-d', name)
        w = Pay(name, login)
        w.sql(f"""update person set auth_user_id = gen_random_uuid();
          create role {login} login; grant core_app to {login};
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'manager', 'org_subtree' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in (select md5('person:' || n)::uuid from generate_series(1, 41) n) and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'hr_partner', 'all' from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(7)}', '{pid(8)}', '{pid(9)}', '{pid(10)}') and upper_inf(a.recorded_during);
          insert into role_assignment (position_id, role_code, scope)
          select a.position_id, 'payroll_admin', case e.person_id when '{pid(ADMIN)}' then 'all' else 'org' end
          from assignment a join employment e on e.id = a.employment_id
          where e.person_id in ('{pid(ADMIN)}', '{pid(NARROW)}') and upper_inf(a.recorded_during);
          insert into position (id, public_id, job_profile_id, supervisory_org_id, location_id, status, valid_during)
          select md5('position:' || n)::uuid, 'POS-HR010-' || n, '{uid('job', 5)}', '{uid('sup', 18)}', '{uid('location', 1)}',
                 'open', daterange('2020-01-01', null) from generate_series(9001, 9002) n;""")
        # The company of team 18, where the changes below are made.
        w.co = w.val(f"""select org_unit_id from org_assignment where employment_id = '{emp(47)}' and org_type = 'company'
                         and upper_inf(recorded_during) and valid_during @> current_date""")
        yield w
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {login}', check=False)


@pytest.fixture(scope='module')
def out(tmp_path_factory):
    return str(tmp_path_factory.mktemp('payroll'))   # outside any git checkout, as the engine requires


@pytest.fixture(scope='module')
def state():
    return {}


# ---------------------------------------------------------------------------------------------------------------
def test_a_period_with_missing_payroll_data_is_blocked_with_the_reasons(w, state):
    before = w.versions()
    p = w.plan()
    assert p['blocked'] and p['export']['kind'] == 'full' and p['export']['version'] == 1
    assert any('no date of birth' in r for r in p['reasons']) and any('no base pay' in r for r in p['reasons'])
    assert {x['problem'] for x in p['exceptions']} >= {'no date of birth is recorded', 'no base pay on the cut-off date'}
    r = w.lock(p, {'file_sha256': 'a' * 64, 'file_bytes': 10})
    assert r.returncode and 'cannot be exported yet' in r.stderr
    state['blocked_plan'] = p
    assert w.versions() == before == '0/0/0'
    # Complete the record, as the owner: a date of birth and legal sex for everyone, base pay where the seed has none.
    w.sql(f"""insert into person_statutory (person_id, date_of_birth, legal_sex, source)
              select p.id, date '1970-01-01' + (row_number() over (order by p.public_id))::int * 37,
                     case when row_number() over (order by p.public_id) % 2 = 0 then 'female' else 'male' end, 'hr'
              from person p on conflict (person_id) do nothing;
              update person_statutory set legal_sex = 'x' where person_id = '{pid(45)}';
              insert into compensation (employment_id, component, amount, currency, frequency, valid_during, event_id)
              select e.id, 'base', 31000, 'GBP', 'annual', daterange(coalesce(e.hire_date, '2020-01-01'), null),
                     (select min(id) from event_log)
              from employment e where e.worker_type = 'employee'
                and not exists (select 1 from compensation c where c.employment_id = e.id and c.component = 'base');""")


@pytest.mark.parametrize('n,why', [(44, 'an employee'), (18, 'a manager'), (7, 'an HR partner'), (NARROW, 'a payroll administrator of one org')])
def test_only_a_payroll_administrator_over_everyone_plans_locks_or_reads(w, n, why):
    for q in (f"select payroll_export_plan('{w.co}', '{MONTH}')", f"select payroll_export_record('{w.co}', '{MONTH}')",
              f"select payroll_export_lock('{w.co}', '{MONTH}', '{'a' * 64}', '{'b' * 64}', 10)",
              'select count(*) from payroll_export_version', 'select count(*) from payroll_export_line',
              f"select * from payroll_export_build('{w.co}', '{FROM}', '{TO}')",
              f"select * from payroll_export_rows('{w.co}', '{FROM}', '{TO}', null)",
                  'select count(*) from payroll_export_key', f"select payroll_export_key_for('{w.co}', '{FROM}', '{TO}')",
                  f"select payroll_export_key_destroy('{w.co}', '{MONTH}')", "select payroll_export_hmac('k'::bytea, 'x')"):
        r = w.as_(n, q + ';')
        assert r.returncode and (REFUSED in r.stderr or 'permission denied' in r.stderr), (why, q, r.stderr)
    # An unknown company reads the same as one you may not export.
    r = w.as_(n, f"select payroll_export_plan('{uuid.uuid4()}', '{MONTH}');")
    assert r.returncode and REFUSED in r.stderr


def test_an_agent_previews_counts_only_no_pay_figure_and_cannot_lock(w):
    before, keys = w.versions(), w.keys()
    logged = w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}'")
    p = w.plan(agent=AGENT)
    assert 'employees' not in p and p['employees_withheld'] and p['control']['employee_count'] > 0 and not p['blocked']
    # No pay figure reaches an agent session, and nothing it could test a guessed salary against (SEC-002, SEC-010).
    assert p['pay_withheld'] and 'total_base_pay' not in json.dumps(p) and 'sha256' not in json.dumps(p)
    assert set(p['control']) == {'employee_count', 'starters', 'leavers', 'currency'} and set(p['file']) == {'lines'}
    assert set(p['export']) == {'company_id', 'company_code', 'period_start', 'period_end', 'version', 'kind'}
    # The agent's preview wrote nothing: no read is logged for it (it read no pay) and no key was made.
    assert w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}'") == logged
    assert w.keys() == keys
    r = w.lock({'export': {'content_sha256': 'e' * 64}}, {'file_sha256': 'a' * 64, 'file_bytes': 10}, agent=AGENT)
    assert r.returncode and 'not by an agent' in r.stderr
    assert w.versions() == before and w.keys() == keys


def test_the_full_export_ties_to_people_analytics_and_lists_what_comes_after_the_cut_off(w, out, state, maker):
    # Before the export: a pay rise inside the period, one after the cut-off, a starter and a leaver in the period.
    state['rise'] = w.pay_change(47, '2031-03-10', 51000)
    w.pay_change(46, '2031-04-15', 47000)
    state['hired'], state['starter'] = w.starter('Rowan', 9001, w.co)
    _, nowhere = w.starter('Robin', 9002, None)     # hired with no company: in no export, and every plan says so
    r = w.event(18, 'termination', {'employment_id': emp(48), 'last_day': '2031-03-21', 'reason_code': 'resignation'}, dry_run=False)
    w.through(r['bp_instance_id'])
    assert w.val(f"select termination_date from employment where id = '{emp(48)}'") == '2031-03-21'
    old46 = w.val(f"select to_char(amount, 'FM999999990.00') from compensation where employment_id = '{emp(46)}' and component = 'base' and upper_inf(recorded_during) and valid_during @> date '{TO}'")

    logged = int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}' and class = 'compensation'"))
    p = w.plan()
    assert not p['blocked'] and p['export']['kind'] == 'full' and p['removed'] == []
    n = p['control']['employee_count']
    assert n == len(p['employees']) == p['file']['lines'] and p['control']['starters'] == 1 and p['control']['leavers'] == 1
    # The control totals are the people analytics totals for the same period (acceptance criterion 2).
    assert control(p) == w.totals(FROM, TO)
    lost = w.val(f"select worker_number from employment where id = '{nowhere}'")
    assert {'employee_number': lost, 'problem': 'has no company on the cut-off date, so is in no payroll export'} in p['exceptions']
    assert lost not in [e['employee_number'] for e in p['employees']]
    # Every employee whose record the plan returned is a logged pay read by the administrator (their own is not).
    nums = ','.join(f"'{e['employee_number']}'" for e in p['employees'])
    people = int(w.val(f"select count(distinct person_id) from employment where worker_number in ({nums}) and person_id <> '{pid(ADMIN)}'"))
    assert n - 2 <= people <= n     # one person in the seed holds two employments; the administrator may be on the payroll
    assert int(w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}' and class = 'compensation'")) - logged == people

    rec = {e['employee_number']: e for e in p['employees']}
    assert sum(1 for e in rec.values() if FROM <= e['start_date'] <= TO) == 1 and rec['W00048']['end_date'] == '2031-03-21'
    assert f"{sum(round(float(e['annual_salary']) * 100) for e in rec.values()) / 100:.2f}" == p['control']['total_base_pay']
    assert (rec['W00047']['annual_salary'], rec['W00047']['salary_effective_from'], rec['W00047']['payment_type']) == ('51000.00', '2031-03-10', 'Salary')
    # A change effective after the cut-off is not in the records and is listed for the next period (criterion 4).
    assert rec['W00046']['annual_salary'] == old46 != '47000.00'
    nxt = {'employee_number': 'W00046', 'change': 'pay_change', 'effective_date': '2031-04-15'}
    assert nxt in p['next_period'] and all(x['effective_date'] > TO for x in p['next_period'])
    # Person 45's legal sex is X: sent as it is for the engine to blank, and listed (decision DEC-001).
    assert rec['W00045']['legal_sex'] == 'X' and 'DEC-001' in next(x for x in p['exceptions'] if x['employee_number'] == 'W00045')['problem']
    assert set(rec['W00047']) == {'employee_number', 'first_name', 'last_name', 'date_of_birth', 'legal_sex', 'email', 'start_date',
                                  'end_date', 'annual_salary', 'salary_effective_from', 'payment_type', 'change'}   # no bank, ID or address

    made = maker(p, out)
    r = w.lock(p, made)
    assert r.returncode == 0, r.stderr
    rec = json.loads(w.last(r))
    v = rec['versions'][0]
    assert rec['locked_version'] == 1 and not rec['unchanged'] and len(rec['versions']) == 1
    assert (v['kind'], v['locked_by'], v['control'], v['file']) == (
        'full', pid(ADMIN), p['control'], {'lines': n, 'total_base_pay': p['file']['total_base_pay'],
                                           'sha256': made['file_sha256'], 'bytes': made['file_bytes']})
    assert v['lines'] == {'new': n, 'changed': 0, 'removed': 0} and nxt in v['next_period']
    # One event, by the person, with counts and hashes and no pay.
    ev = json.loads(w.val(f"select row_to_json(e) from event_log e where id = {v['event_id']}"))
    assert (ev['event_type'], ev['subject_id'], ev['actor_person_id'], ev['via_agent']) == ('payroll.exported', w.co, pid(ADMIN), None)
    assert ev['payload']['file_sha256'] == made['file_sha256'] and 'total_base_pay' not in json.dumps(ev['payload'])
    state.update(v1=made, plan1=p, n=n)


def test_the_same_period_again_gives_the_same_bytes_and_records_nothing(w, out, state, maker):
    before = w.versions()
    p = w.plan()
    assert p['export']['kind'] == 'rerun' and p['export']['version'] == 1
    assert p['export']['content_sha256'] == state['plan1']['export']['content_sha256']
    assert p['export']['recorded_file_sha256'] == state['v1']['file_sha256']
    again = maker(p, out, reissue=True)
    assert open(again['path'], 'rb').read() == open(state['v1']['path'], 'rb').read()   # byte-identical (criterion 1)
    r = w.lock(p, again)
    assert r.returncode == 0 and json.loads(w.last(r))['unchanged'] is True
    # A file that is not the recorded one is refused.
    r = w.lock(p, {'file_sha256': 'c' * 64, 'file_bytes': 5})
    assert r.returncode and 'must be the recorded one' in r.stderr
    state.update(rerun1=again, rerun_plan=p)
    assert w.versions() == before


def test_a_locked_version_is_kept_as_written_and_a_stale_plan_is_refused(w, state):
    for q in ('update payroll_export_version set employee_count = 1', 'delete from payroll_export_version',
              'truncate payroll_export_line', 'update payroll_export_line set record_hmac = null', 'delete from payroll_export_line',
              f"update payroll_export set reference = 'x' where company_id = '{w.co}'", f"delete from payroll_export where company_id = '{w.co}'"):
        r = w.sql(q, check=False)   # the owner, with no session
        assert r.returncode and 'kept as written' in r.stderr, q
    # A payroll_export row without a version (as 0027 to 0043 and their tests write) is as before.
    w.sql("insert into payroll_export (period, reference) values (daterange('2040-01-01', '2040-02-01'), 'legacy'); "
          "update payroll_export set reference = 'legacy 2' where reference = 'legacy'; delete from payroll_export where reference = 'legacy 2'")
    # The readers of payroll_export see the locked period: a change from mid-March reaches April first.
    assert w.val("select core_pay_period_from('2031-03-15')") == '[2031-04-01,2031-05-01)'
    # The line holds a hash, never the record.
    assert w.val("select string_agg(column_name, ',' order by ordinal_position) from information_schema.columns where table_name = 'payroll_export_line'") \
        == 'version_id,employment_id,change,record_hmac'
    # The hash is keyed (HMAC-SHA256 under the period's random key): the plain sha256 of a record, which anyone who
    # guessed a name, a date of birth and a salary could compute, matches no line. The key itself is kept as written.
    assert w.val("select payroll_export_hmac(decode(repeat('0b', 20), 'hex'), 'Hi There')") \
        == 'b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7'          # RFC 4231, test case 1
    key = f"(select key from payroll_export_key where company_id = '{w.co}' and period = daterange('{FROM}', date '{TO}' + 1))"
    assert w.val(f"select length({key})") == '32' and w.keys() == '1'
    lines = "payroll_export_line l join payroll_export_version v on v.id = l.version_id and v.version = 1"
    assert w.val(f"select count(*) from payroll_export_rows('{w.co}', '{FROM}', '{TO}', {key}) x join {lines} on l.employment_id = x.employment_id and l.record_hmac = x.rec_hmac") == str(state['n'])
    assert w.val(f"""select count(*) from payroll_export_rows('{w.co}', '{FROM}', '{TO}', {key}) x join {lines}
                     on l.record_hmac = encode(sha256(convert_to(x.rec::text, 'UTF8')), 'hex')""") == '0'
    assert w.val(f"select count(*) from payroll_export_version v where v.content_sha256 = '{state['plan1']['export']['content_sha256']}'") == '1'
    for q in ("update payroll_export_key set key = decode(repeat('00', 32), 'hex')", 'delete from payroll_export_key', 'truncate payroll_export_key'):
        r = w.sql(q, check=False)
        assert r.returncode and 'kept as written' in r.stderr, q
    r = w.as_(ADMIN, 'select count(*) from payroll_export_key;')
    assert r.returncode and 'permission denied' in r.stderr
    stale = {'export': {'content_sha256': 'd' * 64}}
    r = w.lock(stale, {'file_sha256': 'a' * 64, 'file_bytes': 10})
    assert r.returncode and 'plan again' in r.stderr


def test_after_a_correction_the_rerun_holds_only_the_delta_and_the_first_version_stays(w, out, state, maker):
    v1 = w.record()['versions'][0]
    # A correction of the March pay rise (HR-004, through its pay review, HR-032).
    w.fix(7, w.correct(7, state['rise'], {'pay': {'amount': 52500}}, dry_run=False))
    p = w.plan()
    assert p['export']['kind'] == 'delta' and p['export']['version'] == 2 and not p['blocked']
    assert [(e['employee_number'], e['change'], e['annual_salary']) for e in p['employees']] == [('W00047', 'changed', '52500.00')]
    assert p['file'] == {'lines': 1, 'total_base_pay': '52500.00'} and p['control']['employee_count'] == state['n']
    assert control(p) == w.totals(FROM, TO)     # the period's totals as known now
    # The file now holds one employee, so its total is that person's salary: an agent session is not given it, nor
    # the period total it could subtract from, nor a hash of the one record. No pay read is logged for the agent.
    logged = w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}'")
    pa = w.plan(agent=AGENT)
    assert (pa['export']['kind'], pa['file'], pa['removed']) == ('delta', {'lines': 1}, []) and 'employees' not in pa
    assert not any(x in json.dumps(pa) for x in ('52500', 'total_base_pay', 'sha256', 'annual_salary', p['control']['total_base_pay']))
    assert w.val(f"select count(*) from read_log where reader_person_id = '{pid(ADMIN)}'") == logged
    made = maker(p, out)
    r = w.lock(p, made)
    assert r.returncode == 0, r.stderr
    rec = json.loads(w.last(r))
    assert rec['locked_version'] == 2 and [v['version'] for v in rec['versions']] == [1, 2]
    assert rec['versions'][0] == v1                                   # the earlier record is kept, unchanged
    v2 = rec['versions'][1]
    assert v2['kind'] == 'delta' and v2['lines'] == {'new': 0, 'changed': 1, 'removed': 0}
    assert v2['file']['sha256'] == made['file_sha256'] != v1['file']['sha256'] and v2['control'] == p['control']
    # The delta version reruns to the same bytes too.
    again = w.plan()
    assert again['export']['kind'] == 'rerun' and again['export']['version'] == 2
    twice = maker(again, out, reissue=True)
    assert open(twice['path'], 'rb').read() == open(made['path'], 'rb').read()
    state.update(v2=made, plan2=p)
    # The record, read by an agent session: versions, counts and lists, and no pay figure or hash of either version.
    ra = w.record(agent=AGENT)
    assert [(v['version'], v['kind'], v['lines']) for v in ra['versions']] == [(v['version'], v['kind'], v['lines']) for v in rec['versions']]
    for va in ra['versions']:
        assert va['pay_withheld'] and set(va['control']) == {'employee_count', 'starters', 'leavers', 'currency'}
        assert set(va['file']) == {'lines', 'bytes'} and va['locked_by'] == pid(ADMIN)
    assert not any(x in json.dumps(ra) for x in ('52500', 'total_base_pay', 'sha256', v2['control']['total_base_pay'], made['file_sha256']))


def test_an_employee_who_drops_out_of_the_period_is_listed_as_removed(w, state):
    # The March starter's hire is rescinded: they are no longer in the period.
    w.fix(7, w.rescind(7, state['hired'], dry_run=False))
    p = w.plan()
    assert p['export']['kind'] == 'delta' and p['export']['version'] == 3
    gone = w.val(f"select worker_number from employment where id = '{state['starter']}'")
    assert p['removed'] == [{'employee_number': gone}] and p['employees'] == [] and p['file']['lines'] == 0
    assert p['control']['starters'] == 0 and p['control']['employee_count'] == state['n'] - 1 and control(p) == w.totals(FROM, TO)
    # Nothing to send: no file, and the version says so.
    r = w.lock(p, {'file_sha256': 'a' * 64, 'file_bytes': 10})
    assert r.returncode and 'no records to send has no file' in r.stderr
    r = w.lock(p, None)
    assert r.returncode == 0, r.stderr
    v3 = json.loads(w.last(r))['versions'][2]
    assert v3['lines'] == {'new': 0, 'changed': 0, 'removed': 1} and v3['file']['sha256'] is None
    assert w.plan()['export']['kind'] == 'rerun'


def test_at_the_end_of_retention_the_key_is_destroyed_and_the_locked_record_stays(w, state):
    before, rec = w.versions(), w.record()
    # Not for a session: the owner (a retention job) destroys the key of one period.
    r = w.as_(ADMIN, f"select payroll_export_key_destroy('{w.co}', '{MONTH}');")
    assert r.returncode and 'permission denied' in r.stderr and w.keys() == '1'
    assert w.val(f"select payroll_export_key_destroy('{w.co}', '{MONTH}')") == 't' and w.keys() == '0'
    assert w.val(f"select payroll_export_key_destroy('{w.co}', '{MONTH}')") == 'f'
    # The locked record stands as written; the period can no longer be planned or locked, and no new key is made.
    assert w.record() == rec and w.versions() == before
    r = w.as_(ADMIN, f"select payroll_export_plan('{w.co}', '{MONTH}');")
    assert r.returncode and 'destroyed at the end of its retention' in r.stderr
    r = w.lock(state['plan2'], state['v2'])
    assert r.returncode and 'destroyed at the end of its retention' in r.stderr
    pa = w.plan(agent=AGENT)
    assert pa['blocked'] and any('destroyed at the end of its retention' in x for x in pa['reasons'])
    assert w.keys() == '0' and w.versions() == before
    # Without the key a line's hash matches nothing that can be computed from the record.
    assert w.val(f"select count(*) from payroll_export_rows('{w.co}', '{FROM}', '{TO}', null) x where x.rec_hmac is not null") == '0'


@pytest.mark.parametrize('month,starters,leavers', [('2026-03-10', 1, 0), ('2026-08-10', 0, 1), ('2026-11-10', 0, 0)])
def test_control_totals_match_people_analytics_on_the_seeds_own_starter_and_leaver(w, month, starters, leavers):
    d = datetime.date.fromisoformat(month).replace(day=1)
    last = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)
    w.co_was, w.co = w.co, w.val("select id from org_unit where org_type = 'company' and code = 'DEMO-UK'")
    try:
        p = w.plan(month=month)
        assert (p['control']['starters'], p['control']['leavers']) == (starters, leavers)
        assert control(p) == w.totals(d.isoformat(), last.isoformat())
        assert p['control']['employee_count'] == len(p['employees']) > 100
    finally:
        w.co = w.co_was
