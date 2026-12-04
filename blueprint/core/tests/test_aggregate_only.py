"""SEC-050 (core 0057): an aggregate-only grant gives totals and never rows, and rpt_aggregate is the one way to them:
closed input, small cells suppressed (one and two dimensions), nothing suppressed for a reader who sees every row, an
agent always suppressed, every call logged and counted against a daily budget.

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
APP = f'sec050_app_{TAG}'
ANALYST, HRA, SEC, PLAIN, BOTH = 44, 10, 11, 45, 46   # workforce_analyst (all); hr_admin (all); security_admin; nobody; analyst + agent
PEELER, DIFFER = 47, 48                                # two more analysts with their own daily budgets


def pid(n):
    return str(uuid.UUID(hashlib.md5(f'person:{n}'.encode()).hexdigest()))


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-F', '|', '-v', 'ON_ERROR_STOP=1', '-d', self.name, '-f', '-'],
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

    def rows(self, n, q, **kw):
        r = self.session(n, q, **kw)
        assert r.returncode == 0, r.stderr
        return [line.split('|') for line in r.stdout.strip().splitlines() if line]

    def refused(self, n, q, text, **kw):
        r = self.session(n, q, **kw)
        assert r.returncode != 0 and text in r.stderr, (r.stdout, r.stderr)


@pytest.fixture(scope='module')
def db():
    d = DB(f'core_sec050_{TAG}')
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {d.name}')
    try:
        run(os.path.join(CORE, 'migrate.sh'), '-d', d.name)
        run(os.path.join(CORE, 'seed.sh'), '-d', d.name)
        d.sql(f"""update person set auth_user_id = gen_random_uuid() where auth_user_id is null;
          create role {APP} login; grant core_app to {APP};
          insert into role_assignment (position_id, role_code, scope)
          select w.position_id, r.role, 'all' from worker_current w
            join (values ('{pid(ANALYST)}'::uuid, 'workforce_analyst'), ('{pid(BOTH)}'::uuid, 'workforce_analyst'),
                         ('{pid(PEELER)}'::uuid, 'workforce_analyst'), ('{pid(DIFFER)}'::uuid, 'workforce_analyst'),
                         ('{pid(HRA)}'::uuid, 'hr_admin'), ('{pid(SEC)}'::uuid, 'security_admin')) r(person, role)
              on r.person = w.person_id;""")
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d.name} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {APP}', check=False)


def agg(db, n, metric, dims=(), filters=None, as_of=None, **claims):
    arr = 'array[' + ','.join(f"'{x}'" for x in dims) + ']::text[]'
    f = json.dumps(filters or {})
    a = f", date '{as_of}'" if as_of else ''
    return db.rows(n, f"select * from rpt_aggregate('{metric}', {arr}, '{f}'{a});", **claims)


def total(rows):
    return next(r for r in rows if r[0] == '(total)')


def test_an_aggregate_grant_reads_no_rows(db):
    # Everything an analyst reads row by row is their own record: the aggregate grant adds nothing to any row path.
    me = db.rows(ANALYST, "select count(*), count(annual_base_pay) from rpt_headcount;")
    assert me == [['1', '1']]
    assert db.rows(ANALYST, "select count(*) from compensation;") == db.rows(PLAIN, "select count(*) from compensation;")
    assert db.rows(ANALYST, f"select core_can_read('{pid(HRA)}', 'compensation'), core_reads_all('compensation');") == [['f', 'f']]
    assert db.val("select access from role_class_grant where role_code = 'workforce_analyst' and class = 'compensation'") == 'aggregate'


def test_small_cells_are_suppressed_with_a_complement(db):
    rows = agg(db, ANALYST, 'headcount', ['job_profile'])
    cells = [r for r in rows if r[0] != '(total)']
    hidden = [r for r in cells if r[4] == 't']
    shown = [r for r in cells if r[4] == 'f']
    assert all(int(r[2]) >= 5 for r in shown)
    assert all(r[2] == '' and r[3] == '' for r in hidden)
    assert len(hidden) >= 2                       # the seed has a one-person CEO cell, so a complement is hidden too
    # The truth, as the owner: what is hidden holds at least five people, so the total gives nothing away.
    truth = dict(r.split('|') for r in db.val("""select j.code, count(*) from rpt_headcount_on(current_date, now()) h
                       join job_profile j on j.id = h.job_profile_id where h.is_primary group by 1""").splitlines())
    assert sum(int(truth[r[0]]) for r in hidden) >= 5
    assert int(total(rows)[2]) == sum(int(v) for v in truth.values())   # everyone in the seed has a job profile


def test_two_dimensions_suppress_every_row_and_column(db):
    rows = [r for r in agg(db, ANALYST, 'headcount', ['job_profile', 'company']) if r[0] != '(total)']
    truth = {(a, b): int(c) for a, b, c in (line.split('|') for line in db.val(
        """select j.code, o.code, count(*) from rpt_headcount_on(current_date, now()) h join job_profile j on j.id = h.job_profile_id
           join org_unit o on o.id = h.company_id where h.is_primary group by 1, 2""").splitlines())}
    hidden = {(r[0], r[1]) for r in rows if r[4] == 't'}
    assert hidden, 'the seed has small cells'
    for axis in (0, 1):
        for g in {k[axis] for k in hidden}:
            hs = [truth[k] for k in hidden if k[axis] == g]
            others = [k for k in truth if k[axis] == g and k not in hidden]
            assert (len(hs) >= 2 and sum(hs) >= 5) or not others, (axis, g, hs)


def test_average_pay_hides_small_cells_and_mixed_currencies(db):
    rows = agg(db, ANALYST, 'average_base_pay', ['company'])
    cells = [r for r in rows if r[0] != '(total)' and r[4] == 'f' and r[3]]
    assert cells and all(float(r[3]) > 0 and float(r[3]) % 1000 == 0 for r in cells)   # one currency each, to the thousand
    t = total(rows)
    assert t[3] == ''                             # the companies pay in different currencies: no average across them
    hidden = [r for r in agg(db, ANALYST, 'average_base_pay', ['job_profile']) if r[4] == 't']
    assert hidden and all(r[3] == '' for r in hidden)
    # A reader who sees every row gets the exact figure.
    assert any(float(r[3]) % 1000 for r in agg(db, HRA, 'average_base_pay', ['company']) if r[3])


def test_pay_is_suppressed_on_the_people_with_pay(db):
    # people counts those with base pay, and a cell with five people but fewer than five salaries is hidden.
    truth = {a: (int(n), int(p)) for a, n, p in (line.split('|') for line in db.val(
        """select o.code, count(*), count(h.annual_base_pay) from rpt_headcount_on(current_date, now()) h
           join org_unit o on o.id = h.location_id where h.is_primary group by 1""").splitlines())}
    rows = [r for r in agg(db, ANALYST, 'average_base_pay', ['location']) if r[0] != '(total)']
    for r in rows:
        if r[4] == 'f':
            assert int(r[2]) == truth[r[0]][1] and (truth[r[0]][1] == 0 or truth[r[0]][1] >= 5), r
        else:
            assert r[2] == ''
    assert all(r[4] == 't' for r in rows if 1 <= truth[r[0]][1] < 5)


def test_a_suppressed_reader_cannot_fetch_a_complement(db):
    # Core review of #423: average pay by pay_grade for one company, then the complement grade alone through a filter,
    # then the company total, gave the one G5 person's pay by subtraction. Filters, and value metrics by two
    # dimensions, are refused to a suppressed reader, so the first and second calls never run.
    for n, claims in ((ANALYST, {}), (HRA, {'via_agent': 'people-bot', 'task': 't9'})):
        db.refused(n, """select * from rpt_aggregate('average_base_pay', array['pay_grade'], '{"company":"DEMO-US"}');""",
                   'filters need a reader who sees every row', **claims)
        db.refused(n, """select * from rpt_aggregate('average_base_pay', '{}', '{"company":"DEMO-US","pay_grade":"G4"}');""",
                   'filters need a reader who sees every row', **claims)
        db.refused(n, """select * from rpt_aggregate('headcount', '{}', '{"job_profile":"DIR"}');""",
                   'filters need a reader who sees every row', **claims)
        db.refused(n, "select * from rpt_aggregate('average_base_pay', array['pay_grade', 'company']);",
                   'takes one dimension', **claims)
    # The one-table version of the attack: total minus what is shown is what is hidden, at least five people's worth.
    rows = agg(db, ANALYST, 'average_base_pay', ['pay_grade'])
    hidden = [r for r in rows if r[4] == 't']
    shown = [r for r in rows if r[4] == 'f' and r[0] != '(total)']
    assert hidden and int(total(rows)[2]) - sum(int(r[2]) for r in shown) >= 5
    # A reader who sees every row keeps filters and exact figures.
    assert agg(db, HRA, 'average_base_pay', ['pay_grade'], {'company': 'DEMO-US'})


def test_a_reader_who_sees_every_row_is_not_suppressed(db):
    rows = agg(db, HRA, 'headcount', ['job_profile'])
    assert all(r[4] == 'f' for r in rows)
    assert any(r[0] == 'CEO' and r[2] == '1' for r in rows)


def test_an_agent_is_always_suppressed(db):
    rows = agg(db, HRA, 'headcount', ['job_profile'], via_agent='people-bot', task='t1')
    assert any(r[0] == 'CEO' and r[4] == 't' for r in rows)


def test_a_plain_employee_reaches_only_themselves(db):
    # With no aggregate grant the population is what they may read: their own record, which they see, so it is shown.
    rows = agg(db, PLAIN, 'headcount')
    assert total(rows)[2] == '1' and total(rows)[4] == 'f'
    # An analyst who also reads their own row still gets everyone else's figures suppressed where small.
    assert any(r[0] == 'CEO' and r[4] == 't' for r in agg(db, ANALYST, 'headcount', ['job_profile']))


def test_the_input_is_closed(db):
    db.refused(ANALYST, "select * from rpt_aggregate('salary_of_ceo');", 'metric is one of')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', array['company','location','job_profile']);", 'up to two')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', array['person_id']);", 'up to two')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', '{}', '{\"worker_number\": \"W-1\"}');", 'filters are')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', '{}', '{\"company\": 1}');", 'filters are')
    db.refused(ANALYST, "set local timezone = 'Pacific/Kiritimati'; select * from rpt_aggregate('headcount', '{}', '{}', (now() at time zone 'UTC')::date + 1);",
               'today (UTC)')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', '{}', '{}', date '2026-01-15');", 'last day of a past month')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount', '{}', '{}', current_date + 31);", 'last day of a past month')
    agg(db, ANALYST, 'headcount', as_of='2026-01-31')
    db.refused(ANALYST, "select * from rpt_aggregate('headcount');", 'read-only', read_only=True)


def test_calls_are_logged_and_budgeted(db):
    before = int(db.val(f"select count(*) from aggregate_log where reader_person_id = '{pid(BOTH)}'"))
    agg(db, BOTH, 'fte', ['company'], purpose='workforce plan', channel='text_to_sql')
    row = db.val(f"""select metric, dimensions, suppressed, purpose, channel from aggregate_log
                     where reader_person_id = '{pid(BOTH)}' order by id desc limit 1""")
    assert row == 'fte|{company}|t|workforce plan|text_to_sql'
    assert int(db.val(f"select count(*) from aggregate_log where reader_person_id = '{pid(BOTH)}'")) == before + 1
    db.sql(f"""insert into aggregate_log (reader_person_id, metric, dimensions, filters, as_of, population, cells, hidden, suppressed)
               select '{pid(BOTH)}', 'fte', '{{}}', '{{}}', current_date, 0, 0, 0, true from generate_series(1, core_aggregate_budget())""")
    db.refused(BOTH, "select * from rpt_aggregate('fte');", 'daily budget')
    # The log is append-only and nobody reads it directly; security_admin reads it through aggregate_queries.
    db.refused(SEC, "select count(*) from aggregate_log;", 'permission denied')
    assert int(db.rows(SEC, f"select count(*) from aggregate_queries() where reader_person_id = '{pid(BOTH)}';")[0][0]) > 0
    db.refused(ANALYST, "select * from aggregate_queries();", 'security_admin, privacy_officer or the auditor')
    db.refused(SEC, "select * from aggregate_queries();", 'never an agent', via_agent='bot')
    r = db.sql(f"update aggregate_log set metric = 'x' where reader_person_id = '{pid(BOTH)}'", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr


def test_a_caller_temp_table_or_function_changes_nothing(db):
    # rpt_aggregate keeps its working set in arrays and its search_path puts pg_temp last.
    rows = db.rows(ANALYST, """create temp table rpt_aggregate_pop (person_id uuid, visible boolean);
      create function pg_temp.core_reads_all(text, boolean default false) returns boolean language sql as 'select true';
      select * from rpt_aggregate('headcount', array['job_profile']);""")
    assert any(r[4] == 't' for r in rows)


def test_the_budget_holds_across_time_zones_and_concurrent_calls(db):
    who = pid(ANALYST)
    db.sql(f"""insert into aggregate_log (reader_person_id, metric, dimensions, filters, as_of, population, cells, hidden, suppressed)
               select '{who}', 'fte', '{{}}', '{{}}', current_date, 0, 0, 0, true
                 from generate_series(1, core_aggregate_budget() - 3
                                         - (select count(*) from aggregate_log where reader_person_id = '{who}'
                                                                                and day = core_aggregate_today()))""")
    procs = [subprocess.Popen(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', db.name, '-f', '-'], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(6)]
    auth = db.val(f"select auth_user_id from person where id = '{who}'")
    for p in procs:
        p.stdin.write(f"""begin; set local session authorization {APP}; set local role core_app;
          set local request.jwt.claims = '{json.dumps({'sub': auth})}';
          select pg_sleep(0.2); select count(*) from rpt_aggregate('headcount'); commit;""")
        p.stdin.close()
    ok = sum(p.wait() == 0 for p in procs)
    assert ok == 3
    assert int(db.val(f"select count(*) from aggregate_log where reader_person_id = '{who}' and day = core_aggregate_today()")) == int(db.val("select core_aggregate_budget()"))
    # Another time zone is not another day.
    for tz in ('Pacific/Kiritimati', 'Pacific/Pago_Pago'):
        db.refused(ANALYST, f"set local timezone = '{tz}'; select * from rpt_aggregate('headcount');", 'daily budget')


def test_the_log_is_purged_after_two_years_and_only_then(db):
    db.sql(f"""alter table aggregate_log disable trigger aggregate_log_append_only;
               insert into aggregate_log (at, day, reader_person_id, metric, dimensions, filters, as_of, population, cells, hidden, suppressed)
               values (now() - interval '3 years', current_date - 1100, '{pid(PLAIN)}', 'fte', '{{}}', '{{}}', current_date - 1100, 0, 0, 0, true);
               alter table aggregate_log enable trigger aggregate_log_append_only;""")
    r = db.sql(f"delete from aggregate_log where reader_person_id = '{pid(PLAIN)}' and at < now() - interval '2 years'", check=False)
    assert r.returncode != 0 and 'append-only' in r.stderr
    assert int(db.val('select aggregate_log_purge()')) >= 1
    assert db.val(f"select count(*) from aggregate_log where at < now() - interval '2 years'") == '0'
    assert int(db.val(f"select count(*) from aggregate_log where reader_person_id = '{pid(PLAIN)}'")) >= 1   # recent rows stay
    assert db.val("select has_function_privilege('core_app', 'aggregate_log_purge()', 'execute')") == 'f'


def test_explain_access_says_aggregate_only(db):
    r = db.rows(ANALYST, f"select explain_access('{pid(HRA)}', 'compensation.annual_base_pay') ->> 'reason';")
    assert r == [['aggregate only (rpt_aggregate)']]
    assert db.rows(PLAIN, f"select explain_access('{pid(HRA)}', 'compensation.annual_base_pay') ->> 'reason';") == [['no grant']]


DIMS = ['worker_type', 'company', 'cost_center', 'location', 'supervisory_org', 'job_profile', 'pay_grade']


def peel(cells, rows, cols, grand):
    """What an attacker works out exactly from a 2D table and the public margins, by elimination over the rationals:
    a hidden cell is determined when its unit vector lies in the row space of the margin equations."""
    from fractions import Fraction
    hidden = sorted(c for c, v in cells.items() if v is None)
    if not hidden:
        return {}
    shown = {c: v for c, v in cells.items() if v is not None}
    eqs = [(lambda c, a=a: c[0] == a, m) for a, m in rows.items()] + [(lambda c, b=b: c[1] == b, m) for b, m in cols.items()]
    eqs.append((lambda c: True, grand))
    m = [[Fraction(int(inl(c))) for c in hidden] + [Fraction(t - sum(v for c, v in shown.items() if inl(c)))]
         for inl, t in eqs if t is not None]
    piv, r = [], 0
    for q in range(len(hidden)):
        p = next((i for i in range(r, len(m)) if m[i][q] != 0), None)
        if p is None:
            continue
        m[r], m[p] = m[p], m[r]
        m[r] = [x / m[r][q] for x in m[r]]
        for i in range(len(m)):
            if i != r and m[i][q] != 0:
                m[i] = [x - m[i][q] * y for x, y in zip(m[i], m[r])]
        piv.append(q)
        r += 1
    found = {}
    for i, q in enumerate(piv):
        if all(m[i][j] == 0 for j in range(len(hidden)) if j != q):
            found[hidden[q]] = int(m[i][-1])
    # Bounds (Core round 4): only groups with people come back, so every hidden cell is at least 1; tighten from each
    # public total until nothing moves, and a cell whose bounds meet is given away too.
    lo = {c: 1 for c in hidden}
    hi = {c: grand if grand is not None else 10 ** 9 for c in hidden}
    lines = [([c for c in hidden if inl(c)], t - sum(v for c, v in shown.items() if inl(c))) for inl, t in eqs if t is not None]
    moved = True
    while moved:
        moved = False
        for members, rest in lines:
            for c in members:
                others_lo = sum(lo[x] for x in members if x != c)
                others_hi = sum(hi[x] for x in members if x != c)
                if rest - others_hi > lo[c]:
                    lo[c], moved = rest - others_hi, True
                if rest - others_lo < hi[c]:
                    hi[c], moved = rest - others_lo, True
    found.update({c: lo[c] for c in hidden if lo[c] == hi[c]})
    return found


def test_no_small_cell_peels_out_of_any_two_dimension_table(db):
    # Core re-review of #423: in job_profile x pay_grade the G4 column held one hidden cell, so the public G4 total gave
    # it, and from it a head of function with no base pay. Every pair, with the one-dimension tables as margins.
    margins = {}
    for d in DIMS:
        rows = agg(db, PEELER, 'headcount', [d])
        margins[d] = {r[0]: (int(r[2]) if r[2] else None) for r in rows if r[0] != '(total)'}
    tried = refused = 0
    for i, a in enumerate(DIMS):
        for b in DIMS[i + 1:]:
            r = db.session(PEELER, f"select * from rpt_aggregate('headcount', array['{a}', '{b}']);")
            if r.returncode:
                assert 'cannot be shown by two dimensions' in r.stderr, r.stderr
                refused += 1
                continue
            tried += 1
            rows = [line.split('|') for line in r.stdout.strip().splitlines() if line]
            cells = {(x[0], x[1]): (int(x[2]) if x[2] else None) for x in rows if x[0] != '(total)'}
            grand = int(total(rows)[2]) if total(rows)[2] else None
            found = peel(cells, margins[a], margins[b], grand)
            assert all(v == 0 or v >= 5 for v in found.values()), (a, b, {c: v for c, v in found.items() if 0 < v < 5})
    assert tried >= 15 and refused <= 6


def test_value_noise_is_fixed_by_the_cell_and_spoils_date_differencing(db):
    # Core re-review of #423: average pay by supervisory_org on two month ends either side of one joiner gave the
    # joiner's pay within 1 to 3%. With noise fixed by the cell's people, the same call agrees with itself, and the
    # difference misses by far more.
    a = agg(db, DIFFER, 'average_base_pay', ['supervisory_org'], as_of='2024-06-30')
    assert a == agg(db, DIFFER, 'average_base_pay', ['supervisory_org'], as_of='2024-06-30')
    ends = [db.val(f"select (date '2024-01-01' + interval '{m + 1} month' - interval '1 day')::date") for m in range(0, 34, 1)]
    truth, seen = {}, {}
    for e in ends:
        truth[e] = {}
        for line in db.val(f"""select o.code, h.person_id, h.annual_base_pay from rpt_headcount_on(date '{e}', now()) h
                               join org_unit o on o.id = h.supervisory_org_id
                              where h.is_primary and h.annual_base_pay is not null""").splitlines():
            org, p, pay = line.split('|')
            truth[e].setdefault(org, {})[p] = float(pay)
        seen[e] = {r[0]: r for r in agg(db, DIFFER, 'average_base_pay', ['supervisory_org'], as_of=e)}
    errors = []
    for e0, e1 in zip(ends, ends[1:]):
        for org, people in truth[e1].items():
            before = truth[e0].get(org, {})
            new = set(people) - set(before)
            if len(new) != 1 or set(before) - set(people) or len(before) < 5:
                continue
            r0, r1 = seen[e0].get(org), seen[e1].get(org)
            if not (r0 and r1 and r0[3] and r1[3]):
                continue
            guess = int(r1[2]) * float(r1[3]) - int(r0[2]) * float(r0[3])
            pay = people[new.pop()]
            errors.append(abs(guess - pay) / pay)
    assert len(errors) >= 5, errors
    errors.sort()
    assert errors[len(errors) // 2] > 0.05, errors     # rounding alone: within 1 to 3%
