"""FAB-012: the dated row scope of the Workforce model. Managers and HR partners see leavers and past team members
for the months those people sat in the viewer's org, and nothing outside those months.

Core has no dated scope (its access chain is about today), so the expectation here cannot be core's own answer as in
test_leak_parity.py. Instead:
  - the whole of sec_scope_month is compared with a second reading of the same rule, written in Postgres against the
    core fixture database (ranges and generate_series, not the gold SQL);
  - the named seed cases (a leaver, a mover seen from both sides, a manager whose own tree changed, a leaver past the
    24-month line, a future-dated transfer) are checked row by row under the role's own row filters;
  - a small made-up company covers what the seed lacks: a hire and a move in one month, a mover who later leaves,
    leave taken before and after a move, leave dated after the end date, and leave still to come;
  - the row filters in the generated role files are compared with the text the checks here work from.

Needs STAGING_RUN; the comparison with core also needs STAGING_DB (as test_leak_parity.py).
"""
import copy
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('fabric_build_dated', ROOT / 'fabric/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
DB = os.environ.get('STAGING_DB')
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
needs_db = pytest.mark.skipif(RUN is None or not DB, reason='set STAGING_RUN and STAGING_DB')
MODEL = json.loads((ROOT / 'fabric/out/model.json').read_text())
AS_OF = MODEL['as_of']
SM = ROOT / 'fabric/workspace/Workforce.SemanticModel/definition'
DATED_TABLES = ('fact_assignment', 'fact_leave_request', 'fact_worker_event')
# The seed's HR-023 cases (blueprint/core/seed/cases.json) and staging/fixture/extra.sql. Sign-in names are
# person<n>@demo.invalid; team 44's manager seat is vacant, so its line runs to person 211 (team 43) and up.
LEAVER, LEAVER_LAST_MONTH = 'W00220', '2026-08-01'            # left team 44 on 2026-08-31
MOVER, MOVE_MONTH = 'W00217', '2026-10-01'                    # team 47 (lead 218) to team 48 (lead 230) on 2026-10-15
AGED_OUT = 'W00301'                                           # left team 44 on 2022-09-30: past the 24-month line
FUTURE_MOVER = 'W00231'                                       # team 48 to team 47 on 2099-02-01
OLD_LEAD, NEW_LEAD, ABOVE = 'person218@demo.invalid', 'person230@demo.invalid', 'person211@demo.invalid'
TOOK_OVER_44, GAVE_UP_44 = 'person233@demo.invalid', 'person228@demo.invalid'


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for name, sql in build.gold_specs():
        con.execute(f'create table {name} as {build.render(sql, "duckdb", AS_OF)}')
    return con


def emp(gold, worker_number):
    return gold.execute('select employment_id from dim_worker where worker_number = ?', [worker_number]).fetchone()[0]


def visible(gold, table, email, role='manager', cols='*'):
    """The rows of one table a viewer sees under the role's row filter, as build.MODELS words it."""
    current = "employment_id in (select employment_id from sec_scope where viewer_email = $e and role_code = $r)"
    scope = "from sec_scope_month where viewer_email = $e and role_code = $r"
    if table == 'dim_worker_current':
        where = current
    elif table == 'dim_worker':
        where = f'{current} or employment_id in (select employment_id {scope})'
    else:
        assert table in DATED_TABLES
        where = (f'{current.replace("$r)", "$r and full_history)")} '
                 f'or slice_month_key in (select slice_month_key {scope})')
    return gold.execute(f'select {cols} from {table} where {where}', {'e': email, 'r': role}).fetchall()


def months_seen(gold, email, worker_number, role='manager'):
    e = emp(gold, worker_number)
    return sorted({str(r[1]) for r in visible(gold, 'fact_assignment', email, role, 'employment_id, month_start')
                   if r[0] == e})


def test_role_files_carry_the_filters_these_checks_work_from():
    """visible() above reads CURRENT and DATED the way the role files state them; any other wording fails here."""
    roles = {r['code']: r for r in MODEL['roles']}
    for code, role in roles.items():
        text = (SM / f'roles/{code}.tmdl').read_text()
        who = lambda t: f'{t}[viewer_email] = LOWER ( USERPRINCIPALNAME () ), {t}[role_code] = "{code}"'
        current = f'[employment_id] IN CALCULATETABLE ( VALUES ( sec_scope[employment_id] ), {who("sec_scope")} )'
        dated = (f'[employment_id] IN CALCULATETABLE ( VALUES ( sec_scope[employment_id] ), {who("sec_scope")}, '
                 'sec_scope[full_history] = TRUE () ) || [slice_month_key] IN CALCULATETABLE ( '
                 f'VALUES ( sec_scope_month[slice_month_key] ), {who("sec_scope_month")} )')
        people = (f'{current} || [employment_id] IN CALCULATETABLE ( VALUES ( sec_scope_month[employment_id] ), '
                  f'{who("sec_scope_month")} )')
        want = {'dim_worker_current': current, 'dim_worker': people, **{t: dated for t in DATED_TABLES}}
        for t, f in want.items():
            if role['row_filter'] is None or t in role['hidden_tables']:
                assert f'tablePermission {t} =' not in text, (code, t)
            else:
                assert f'\ttablePermission {t} = {f}\n' in text, (code, t)
        # a role with no row filter is the directory (all_staff) or sees no table that names a person
        if role['row_filter'] is None and code != 'all_staff':
            assert set(want) <= set(role['hidden_tables']), code
    # all_staff reads names only: every table with months, events or current placement is hidden from it
    assert set(DATED_TABLES) | {'dim_worker_current'} <= set(roles['all_staff']['hidden_tables'])


def test_every_table_that_names_a_person_is_filtered_and_identity_carries_nothing_current():
    for t, tb in MODEL['tables'].items():
        if 'employment_id' in tb['columns'] and not t.startswith('sec_'):
            assert t in build.MODELS[0]['filters'], t
    for t in DATED_TABLES:
        assert build.MODELS[0]['filters'][t] == build.DATED and 'slice_month_key' in MODEL['tables'][t]['columns'], t
    # dim_worker is shown for past team members too, so nothing in it may say where a person is now or that they left
    # nor the statutory details, which an HR partner reads for the people in their scope today only
    current_only = {'employment_status', 'termination_date', 'job_profile_id', 'supervisory_org_id', 'location_id',
                    'manager_employment_id', 'time_type', 'fte', 'company_id', 'cost_center_id', 'date_of_birth', 'legal_sex'}
    assert not current_only & set(MODEL['tables']['dim_worker']['columns'])
    assert current_only <= set(MODEL['tables']['dim_worker_current']['columns'])
    assert 'scope_month_base' not in MODEL['tables']    # the helper lists people a viewer may no longer see
    assert not (SM / 'tables/scope_month_base.tmdl').exists()


@needs_run
def test_the_build_refuses_a_person_table_without_a_row_filter(tmp_path, monkeypatch):
    models = copy.deepcopy(build.MODELS)
    del models[0]['filters']['fact_worker_event']
    monkeypatch.setattr(build, 'MODELS', models)
    with pytest.raises(SystemExit, match='fact_worker_event has a employment_id but no row filter'):
        build.build(RUN, tmp_path)


@needs_run
def test_a_leaver_shows_to_their_line_for_the_months_in_it_and_no_later(gold):
    e = emp(gold, LEAVER)
    seen = months_seen(gold, ABOVE, LEAVER)
    assert seen[0] == '2021-03-01' and seen[-1] == LEAVER_LAST_MONTH and len(seen) == 66   # every month, hire to end
    # identity and the end date (as an event in the leaving month), from the org the person left
    assert e in {r[0] for r in visible(gold, 'dim_worker', ABOVE, cols='employment_id')}
    events = [(r[1], str(r[2])) for r in visible(gold, 'fact_worker_event', ABOVE, cols='employment_id, event_type, event_date')
              if r[0] == e]
    assert sorted(events) == [('hire', '2021-03-01'), ('leave', '2026-08-31')]
    # nothing current: a leaver is in nobody's scope today except a grant over everyone
    assert e not in {r[0] for r in visible(gold, 'dim_worker_current', ABOVE, cols='employment_id')}
    assert gold.execute("select count(*) from sec_scope where employment_id = ? and not full_history", [e]).fetchone()[0] == 0
    # a team lead elsewhere sees nothing of the leaver, in any table
    for t in ('dim_worker', 'dim_worker_current') + DATED_TABLES:
        assert e not in {r[0] for r in visible(gold, t, OLD_LEAD, cols='employment_id')}, t
    # HR admin (a grant over everyone) keeps the whole history, the current row included
    assert len(months_seen(gold, 'person2@demo.invalid', LEAVER, 'hr_admin')) == 66
    assert e in {r[0] for r in visible(gold, 'dim_worker_current', 'person2@demo.invalid', 'hr_admin', 'employment_id')}


@needs_run
def test_a_mover_is_split_between_the_old_and_the_new_manager(gold):
    e = emp(gold, MOVER)
    rows = lambda email: sorted((str(r[1]), str(r[2]), r[3]) for r in visible(
        gold, 'fact_assignment', email, cols='employment_id, valid_from, valid_to, supervisory_org_id') if r[0] == e)
    team47, team48 = [gold.execute('select org_unit_id from dim_org_unit where org_code = ?', [c]).fetchone()[0]
                      for c in ('SUP-047', 'SUP-048')]
    old, new = rows(OLD_LEAD), rows(NEW_LEAD)
    # the old manager: from the hire to the day of the move, and only ever in team 47
    assert old[0][0] == '2023-03-06' and old[-1][:2] == ('2026-10-01', '2026-10-15') and len(old) == 44
    assert {r[2] for r in old} == {team47}
    # the new manager: from the day of the move, and only ever in team 48 (the run month's row is still open)
    assert [r[:2] for r in new] == [('2026-10-15', '2026-11-01'), ('2026-11-01', '2026-12-01'), ('2026-12-01', 'None')]
    assert {r[2] for r in new} == {team48}
    assert not set(old) & set(new)                       # neither sees a row of the other side
    # the old manager keeps the name, but not where the person went: no current row
    assert e in {r[0] for r in visible(gold, 'dim_worker', OLD_LEAD, cols='employment_id')}
    assert e not in {r[0] for r in visible(gold, 'dim_worker_current', OLD_LEAD, cols='employment_id')}
    # the new manager sees the person's current row; the hire event stays with the old manager (it was their hire)
    assert e in {r[0] for r in visible(gold, 'dim_worker_current', NEW_LEAD, cols='employment_id')}
    assert [r[1] for r in visible(gold, 'fact_worker_event', OLD_LEAD, cols='employment_id, event_type') if r[0] == e] == ['hire']
    assert not [r for r in visible(gold, 'fact_worker_event', NEW_LEAD, cols='employment_id') if r[0] == e]
    # the manager above both teams sees every row, once
    assert rows(ABOVE) == sorted(old + new)


@needs_run
def test_a_manager_whose_tree_changed_sees_the_tree_they_hold_today(gold):
    e = emp(gold, LEAVER)
    # took over team 44 on 2026-11-02: its past months, the leaver who left before that included
    assert months_seen(gold, TOOK_OVER_44, LEAVER)[-1] == LEAVER_LAST_MONTH
    assert len(months_seen(gold, TOOK_OVER_44, LEAVER)) == 66
    # covered team 44 until 2026-06-30: none of its people or months any more, the ones they covered then included
    team44 = gold.execute("select org_unit_id from dim_org_unit where org_code = 'SUP-044'").fetchone()[0]
    assert team44 not in {r[0] for r in visible(gold, 'fact_assignment', GAVE_UP_44, cols='supervisory_org_id')}
    assert e not in {r[0] for r in visible(gold, 'dim_worker', GAVE_UP_44, cols='employment_id')}
    assert visible(gold, 'fact_assignment', GAVE_UP_44)   # they still see their own team: the check is not empty


@needs_run
def test_a_leaver_past_24_months_is_counted_but_never_shown(gold):
    e = emp(gold, AGED_OUT)
    assert gold.execute('select count(*) from sec_scope_month where employment_id = ?', [e]).fetchone()[0] == 0
    assert gold.execute('select count(*) from scope_month_base where employment_id = ? and aged_out', [e]).fetchone()[0] > 0
    for email in (ABOVE, TOOK_OVER_44, 'person1@demo.invalid'):
        for t in ('dim_worker', 'dim_worker_current') + DATED_TABLES:
            assert e not in {r[0] for r in visible(gold, t, email, cols='employment_id')}, (email, t)
    # one hidden person is fewer than five: no row, flag or other trace of their months, for any viewer
    assert gold.execute('select count(*) from sec_hidden_month').fetchone()[0] == 0
    assert set(MODEL['tables']['sec_hidden_month']['columns']) == {'viewer_email', 'role_code', 'month_start', 'hidden_headcount'}
    # the line moves with the run date: the 2026-08-31 leaver is still shown, and nobody is hidden without cause
    assert gold.execute("""select count(*) from scope_month_base b join core_employment e on e.id = b.employment_id
        where b.aged_out and (e.termination_date is null or e.termination_date > date '2024-12-01')""").fetchone()[0] == 0
    assert gold.execute("""select count(*) from scope_month_base b join core_employment e on e.id = b.employment_id
        where not b.aged_out and e.termination_date <= date '2024-12-01'""").fetchone()[0] == 0
    # HR admin's grant is over everyone, so it keeps the person
    assert e in {r[0] for r in visible(gold, 'dim_worker', 'person2@demo.invalid', 'hr_admin', 'employment_id')}


@needs_run
def test_nothing_is_dated_after_the_run_and_a_future_transfer_shows_to_nobody_new(gold):
    for t in ('fact_assignment', 'sec_hidden_month', 'scope_month_base'):
        assert gold.execute(f"select count(*) from {t} where month_start > date '{AS_OF}'").fetchone()[0] == 0, t
    for t in DATED_TABLES + ('sec_scope_month',):          # the key ends in YYYYMM
        assert gold.execute(f"select count(*) from {t} where slice_month_key % 1000000 > {AS_OF[:4]}{AS_OF[5:7]}").fetchone()[0] == 0, t
    for t, c in (('fact_assignment', 'valid_from'), ('fact_assignment', 'valid_to'), ('fact_worker_event', 'event_date'),
                 ('dim_worker_current', 'termination_date')):
        assert gold.execute(f"select count(*) from {t} where {c} > date '{AS_OF}' + 1").fetchone()[0] == 0, (t, c)
    # 231 moves to team 47 in 2099: team 47's lead does not see them yet
    e = emp(gold, FUTURE_MOVER)
    for t in ('dim_worker', 'dim_worker_current') + DATED_TABLES:
        assert e not in {r[0] for r in visible(gold, t, OLD_LEAD, cols='employment_id')}, t


@needs_run
def test_month_rows_add_up_to_the_slices_they_were_cut_from(gold):
    """Splitting by month loses and invents nothing: per slice, the month rows tile the slice up to the run date."""
    bad = gold.execute(f"""
        with f as (select assignment_id, min(valid_from) lo, count(*) n, count(distinct month_start) n_months,
                          sum(case when valid_to is null then 1 else 0 end) open_rows from fact_assignment group by 1)
        select count(*) from core_assignment a left join f on f.assignment_id = a.id
        where a.recorded_during_to is null and a.valid_during_from <= date '{AS_OF}'
          and (f.assignment_id is null or f.lo <> a.valid_during_from or f.n <> f.n_months
               or f.open_rows <> case when a.valid_during_to is null or a.valid_during_to > date '{AS_OF}' then 1 else 0 end)""").fetchone()[0]
    assert bad == 0
    # within a slice, each row ends where the next begins
    gaps = gold.execute("""select count(*) from (select valid_to, lead(valid_from) over (partition by assignment_id
        order by valid_from) nxt from fact_assignment) x where nxt is not null and nxt <> valid_to""").fetchone()[0]
    assert gaps == 0
    # headcount on any day is what the unsplit history gives
    for day in ('2021-06-15', '2024-02-29', '2026-10-14', '2026-10-15', AS_OF):
        split = gold.execute(f"""select count(distinct employment_id) from fact_assignment
            where valid_from <= date '{day}' and (valid_to is null or valid_to > date '{day}')""").fetchone()[0]
        whole = gold.execute(f"""select count(distinct employment_id) from core_assignment where recorded_during_to is null
            and valid_during_from <= date '{day}' and (valid_during_to is null or valid_during_to > date '{day}')""").fetchone()[0]
        assert split == whole, day


def hidden_counts(per_month, as_of='2026-12-01', both=False):
    """sec_hidden_month for one viewer 'v' given {month: number of hidden people at month end}."""
    con = duckdb.connect()
    con.execute('create table scope_month_base (viewer_email varchar, role_code varchar, employment_id varchar, '
                'slice_month_key bigint, month_start date, aged_out boolean)')
    con.execute('create table sec_scope (viewer_email varchar, role_code varchar, employment_id varchar, full_history boolean)')
    con.execute('create table fact_assignment (slice_month_key bigint, employment_id varchar, month_start date, '
                'valid_from date, valid_to date, fte double)')
    con.execute(f'create table dim_date as {build.render(dict(build.gold_specs())["dim_date"], "duckdb", as_of)}')
    for month, k in per_month.items():
        m = f"date '{month}'"
        for i in range(k):
            key = (i + 1) * 1000000 + int(month[:4]) * 100 + int(month[5:7])
            con.execute(f"insert into scope_month_base select 'v', 'manager', 'h{i}', {key}, {m}, true")
            con.execute(f"insert into fact_assignment select {key}, 'h{i}', {m}, {m}, null, {0.5 if i % 2 else 1.0}")
        con.execute(f"insert into scope_month_base select 'v', 'manager', 'seen', 99000000, {m}, false")   # a visible person
    if both:   # the viewer also holds a grant over everyone under the same role
        con.execute("insert into sec_scope select 'v', 'manager', 'h' || i, true from range(50) t(i)")
    sql = dict(build.gold_specs())['sec_hidden_month']
    con.execute(f"create table out as {build.render(sql, 'duckdb', as_of)}")
    assert [c[0] for c in con.execute('describe out').fetchall()] == ['viewer_email', 'role_code', 'month_start', 'hidden_headcount']
    return {str(r[0])[:7]: r[1] for r in con.execute('select month_start, hidden_headcount from out order by 1').fetchall()}


def test_hidden_counts_are_one_floored_number_a_year():
    """Made-up counts: the hidden headcount is the year's smallest month, rounded down to five, or nothing at all."""
    months = lambda year, counts: {f'{year}-{i + 1:02d}-01': n for i, n in enumerate(counts) if n}
    per = {**months(2019, [4] * 12),                                    # never five: no trace
           **months(2020, [4, 4, 5, 5, 5, 6, 6, 6, 6, 6, 6, 6]),        # the fifth person arrives in March: no trace
           **months(2021, [6, 6, 7, 7, 7, 7, 7, 6, 5, 5, 5, 9]),        # between 5 and 9 all year: 5, every month
           **months(2022, [12, 11, 11, 11, 11, 11, 10, 10, 10, 10, 10, 10]),
           **months(2023, [10, 10, 10, 0, 10, 10, 10, 10, 10, 10, 10, 10])}   # nobody in April: nothing for the year
    out = hidden_counts(per)
    assert out == {**{f'2021-{m:02d}': 5 for m in range(1, 13)}, **{f'2022-{m:02d}': 10 for m in range(1, 13)}}
    # so a change of 1 to 4 never shows, and a step can only fall between two years
    assert all(abs(a - b) % 5 == 0 for a in out.values() for b in out.values())
    # the run year is judged on its months so far
    assert hidden_counts({'2026-01-01': 5, '2026-02-01': 5, '2026-03-01': 7}, as_of='2026-03-15') == {
        '2026-01': 5, '2026-02': 5, '2026-03': 5}
    # only people there at month end count, and a viewer with a grant over everyone has nothing hidden
    assert hidden_counts(per, both=True) == {}


def test_hidden_headcount_counts_only_people_there_at_month_end():
    """Five hidden people all year, a sixth who leaves mid-December: still five; without the five, nothing."""
    con = duckdb.connect()
    con.execute('create table scope_month_base (viewer_email varchar, role_code varchar, employment_id varchar, '
                'slice_month_key bigint, month_start date, aged_out boolean)')
    con.execute('create table sec_scope (viewer_email varchar, role_code varchar, employment_id varchar, full_history boolean)')
    con.execute('create table fact_assignment (slice_month_key bigint, employment_id varchar, month_start date, '
                'valid_from date, valid_to date, fte double)')
    con.execute(f'create table dim_date as {build.render(dict(build.gold_specs())["dim_date"], "duckdb", "2026-12-01")}')
    for mth in range(1, 13):
        for i in range(10):                                # ten people, five of whom leave on the 20th of each month
            key = (i + 1) * 1000000 + 202000 + mth
            end = f"date '2020-{mth:02d}-20'" if i >= 5 else 'null'
            con.execute(f"insert into scope_month_base select 'v', 'manager', 'h{i}', {key}, date '2020-{mth:02d}-01', true")
            con.execute(f"insert into fact_assignment select {key}, 'h{i}', date '2020-{mth:02d}-01', date '2020-{mth:02d}-01', {end}, 1.0")
    sql = dict(build.gold_specs())['sec_hidden_month']
    assert {r[0] for r in con.execute(f"select hidden_headcount from ({build.render(sql, 'duckdb', '2026-12-01')})").fetchall()} == {5}


def tiny_company(as_of='2026-12-01'):
    """Two teams A and B under one top org, their managers, and people the seed has no case for."""
    con = duckdb.connect()
    con.execute("""
create table core_org_unit as select * from (values ('TOP', 'supervisory', null), ('A', 'supervisory', null), ('B', 'supervisory', null)) t(id, org_type, company_id);
create table core_org_closure as select * from (values ('TOP','TOP'),('TOP','A'),('TOP','B'),('A','A'),('B','B')) t(ancestor_id, descendant_id);
create table core_person as select * from (values ('pa','ma@demo.invalid'),('pb','mb@demo.invalid'),('px','x@demo.invalid'),('py','y@demo.invalid'),
  ('pz','z@demo.invalid'),('pw','w@demo.invalid')) t(id, work_email);
alter table core_person add column public_id varchar; alter table core_person add column preferred_name varchar;
create table core_person_statutory (person_id varchar, date_of_birth date, legal_sex varchar);
create table core_employment as select * from (values
  ('ea','pa','active', date '2020-01-01', cast(null as date)), ('eb','pb','active', date '2020-01-01', null),
  ('ex','px','terminated', date '2026-03-02', date '2026-06-10'), ('ey','py','active', date '2025-01-01', null),
  ('ez','pz','active', date '2024-01-01', null),                       -- moves from A to B on 2026-10-15
  ('ew','pw','active', date '2024-01-01', date '2027-01-31')           -- in A; an end date still to come
) t(id, person_id, status, hire_date, termination_date);
alter table core_employment add column worker_number varchar; alter table core_employment add column worker_type varchar;
alter table core_employment add column original_hire_date date; alter table core_employment add column is_primary boolean;
create table core_position as select * from (values ('posa','A'),('posb','B'),('posx','A'),('posx2','B'),('posy','B'),
  ('posz','A'),('posz2','B'),('posw','A')) t(id, supervisory_org_id);
create table core_assignment as select * from (values
  (1,'ea','posa','A', date '2020-01-01', cast(null as date)), (2,'eb','posb','B', date '2020-01-01', null),
  (3,'ex','posx','A', date '2026-03-02', date '2026-03-20'),          -- hired into A
  (4,'ex','posx2','B', date '2026-03-20', date '2026-06-11'),         -- moved to B in the same month, left from B
  (5,'ey','posy','B', date '2025-01-01', null),
  (6,'ez','posz','A', date '2024-01-01', date '2026-10-15'), (7,'ez','posz2','B', date '2026-10-15', null),
  (8,'ew','posw','A', date '2024-01-01', date '2027-02-01')
) t(id, employment_id, position_id, supervisory_org_id, valid_during_from, valid_during_to);
alter table core_assignment add column recorded_during_to timestamp; alter table core_assignment add column job_profile_id varchar;
alter table core_assignment add column location_id varchar; alter table core_assignment add column manager_employment_id varchar;
alter table core_assignment add column time_type varchar; alter table core_assignment add column fte double;
create table core_org_assignment (employment_id varchar, org_unit_id varchar, org_type varchar, valid_during_from date,
                                  valid_during_to date, recorded_during_to timestamp);
create table core_role_assignment as select * from (values ('posa','manager','org_subtree','A', date '2020-01-01', cast(null as date)),
  ('posb','manager','org_subtree','B', date '2020-01-01', null)) t(position_id, role_code, scope, org_unit_id, valid_during_from, valid_during_to);
create table core_leave_request as select * from (values
  ('l1','ex', date '2026-03-05', date '2026-03-06', 2.0),      -- taken in team A
  ('l2','ex', date '2026-03-25', date '2026-03-26', 2.0),      -- taken in team B, same month
  ('l3','ex', date '2026-06-20', date '2026-06-22', 1.0),      -- dated after the end date, in the leaving month
  ('l4','ey', date '2027-01-11', date '2027-01-15', 5.0),      -- still to come on the run date
  ('l5','ez', date '2026-10-06', date '2027-01-03', 60.0),     -- 90 days that run through the move and past the run date
  ('l6','ew', date '2027-03-01', date '2027-03-05', 5.0),      -- to come, and dated after an end date still to come
  ('l7','ew', date '2027-01-20', date '2027-02-10', 16.0),     -- to come, and runs through that end date
  ('l8','ex', date '2026-06-05', date '2026-06-20', 12.0),     -- 16 days that run past the end date
  ('l9','ey', date '2026-02-27', date '2026-03-01', 1.0)       -- one day over three days and two months
) t(id, employment_id, start_date, end_date, days);
alter table core_leave_request add column plan_code varchar; alter table core_leave_request add column status varchar;
alter table core_leave_request add column reason varchar;""")
    for name, sql in build.gold_specs():
        if name in ('dim_date', 'dim_worker', 'fact_assignment', 'fact_leave_request', 'fact_worker_event',
                    'dim_worker_current', 'sec_scope', 'scope_month_base', 'sec_scope_month', 'sec_hidden_month'):
            con.execute(f'create table {name} as {build.render(sql, "duckdb", as_of)}')
    return con


def test_a_hire_a_move_and_a_leaver_in_a_made_up_company():
    con = tiny_company()
    ma, mb = 'ma@demo.invalid', 'mb@demo.invalid'
    rows = lambda email: sorted((str(r[1]), str(r[2]), r[3]) for r in visible(
        con, 'fact_assignment', email, cols='employment_id, valid_from, valid_to, supervisory_org_id') if r[0] == 'ex')
    # hired into A on 2 March, moved to B on 20 March: A's manager sees the 18 days, B's the rest up to the end date
    assert rows(ma) == [('2026-03-02', '2026-03-20', 'A')]
    assert rows(mb) == [('2026-03-20', '2026-04-01', 'B'), ('2026-04-01', '2026-05-01', 'B'),
                        ('2026-05-01', '2026-06-01', 'B'), ('2026-06-01', '2026-06-11', 'B')]
    events = lambda email: sorted((r[1], str(r[2]), r[3]) for r in visible(
        con, 'fact_worker_event', email, cols='employment_id, event_type, event_date, supervisory_org_id') if r[0] == 'ex')
    assert events(ma) == [('hire', '2026-03-02', 'A')]      # the hire is A's, though B holds the rest of the month
    assert events(mb) == [('leave', '2026-06-10', 'B')]     # a mover who later left: the end date is B's alone
    leave = lambda email: sorted({r[0] for r in visible(con, 'fact_leave_request', email, cols='leave_request_id')})
    assert leave(ma) == ['l1', 'l5', 'l6', 'l7']            # leave taken in A, and upcoming leave of A's current person
    assert leave(mb) == ['l2', 'l4', 'l5', 'l8', 'l9']      # leave taken in B, and B's current person's upcoming leave
    lr = lambda i: [(str(a), str(b), float(c), d) for a, b, c, d in con.execute(
        "select start_date, end_date, leave_days, slice_month_key from fact_leave_request where leave_request_id = ? order by 4 nulls last, 1", [i]).fetchall()]
    # leave dated after a past end date belongs to no slice: nobody with an org grant sees it
    assert lr('l3') == [('2026-06-20', '2026-06-22', 1.0, None)]
    # leave that runs past the end date: the days up to it are B's, the rest is kept on a row with no slice
    assert lr('l8') == [('2026-06-05', '2026-06-10', 4.5, 4 * 1000000 + 202606), ('2026-06-05', '2026-06-20', 7.5, None)]
    # an end date (or a transfer) still to come cuts nothing: the leave stays whole on the row held on the run date
    assert lr('l6') == [('2027-03-01', '2027-03-05', 5.0, 8 * 1000000 + 202612)]
    assert lr('l7') == [('2027-01-20', '2027-02-10', 16.0, 8 * 1000000 + 202612)]
    # leave is cut at a month end too, and the parts of one request add up to it whatever the rounding
    assert lr('l9') == [('2026-02-27', '2026-02-28', 0.67, 5 * 1000000 + 202602), ('2026-03-01', '2026-03-01', 0.33, 5 * 1000000 + 202603)]
    assert con.execute("select count(*) from core_leave_request r where r.days <> (select sum(leave_days) from fact_leave_request f "
                       "where f.leave_request_id = r.id)").fetchone()[0] == 0
    # every part lies inside the assignment row whose key it carries, so it is seen by exactly those who see that row
    assert con.execute("select count(*) from fact_leave_request l left join fact_assignment f on f.slice_month_key = l.slice_month_key "
                       "and f.employment_id = l.employment_id and f.supervisory_org_id = l.supervisory_org_id "
                       "and l.start_date >= f.valid_from and (f.valid_to is null or l.end_date < f.valid_to) "
                       "where l.slice_month_key is not null and f.slice_month_key is null").fetchone()[0] == 0
    assert con.execute("select count(*) from fact_leave_request where slice_month_key is not null").fetchone()[0] == 12
    # upcoming leave is matched on the run month, and carries today's org
    assert con.execute("select slice_month_key, supervisory_org_id from fact_leave_request where leave_request_id = 'l4'"
                       ).fetchone() == (5 * 1000000 + 202612, 'B')
    # leave that runs through a move is cut at the move: each manager sees their own days and no date beyond them
    part = lambda email: [(str(r[1]), str(r[2]), float(r[3]), r[4]) for r in sorted(visible(
        con, 'fact_leave_request', email, cols='leave_request_id, start_date, end_date, leave_days, supervisory_org_id')) if r[0] == 'l5']
    assert part(ma) == [('2026-10-06', '2026-10-14', 6.0, 'A')]            # 9 of 90 days
    assert part(mb) == [('2026-10-15', '2026-10-31', 11.33, 'B'), ('2026-11-01', '2026-11-30', 20.0, 'B'),
                        ('2026-12-01', '2027-01-03', 22.67, 'B')]          # 81 of 90 days, the days to come on the run month
    # an end date still to come is not carried, as a column or as an event
    assert con.execute("select termination_date from dim_worker_current where employment_id = 'ew'").fetchone()[0] is None
    assert con.execute("select count(*) from fact_worker_event where employment_id = 'ew' and event_type = 'leave'").fetchone()[0] == 0
    assert con.execute("select valid_to from fact_assignment where employment_id = 'ew' and month_start = date '2026-12-01'").fetchone()[0] is None
    # nothing current about the leaver for either manager; A's manager keeps the name only
    for email in (ma, mb):
        assert 'ex' not in {r[0] for r in visible(con, 'dim_worker_current', email, cols='employment_id')}
        assert 'ex' in {r[0] for r in visible(con, 'dim_worker', email, cols='employment_id')}
    # two years and a day later the leaver is past the line: no row for either manager, no count (one is fewer than five)
    later = tiny_company('2028-06-11')
    assert later.execute("select count(*) from sec_scope_month where employment_id = 'ex'").fetchone()[0] == 0
    assert later.execute("select count(*) from scope_month_base where employment_id = 'ex' and aged_out").fetchone()[0] == 5
    assert later.execute('select count(*) from sec_hidden_month').fetchone()[0] == 0
    for email in (ma, mb):
        for t in ('dim_worker', 'dim_worker_current') + DATED_TABLES:
            assert 'ex' not in {r[0] for r in visible(later, t, email, cols='employment_id')}, (email, t)
    # the day before, they are still shown
    assert tiny_company('2028-06-09').execute("select count(*) from sec_scope_month where employment_id = 'ex'").fetchone()[0] == 5


def psql(q):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-F', ',', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', '-'],
                       input=q, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@needs_db
def test_the_dated_scope_equals_a_second_reading_of_core(gold):
    """Every (viewer, role, employment, month) pair, and who is past the 24-month line, worked out again in Postgres
    on the core tables themselves. Any extra pair is a leak; any missing pair is history a manager should have."""
    out = psql(f"""
with months as (select generate_series(date '2015-01-01', date_trunc('month', date '{AS_OF}'), interval '1 month')::date as m),
holder as (
  select a.position_id, pos.supervisory_org_id, lower(p.work_email) as email
  from assignment a join employment e on e.id = a.employment_id join person p on p.id = e.person_id
  join position pos on pos.id = a.position_id
  where upper_inf(a.recorded_during) and a.valid_during @> date '{AS_OF}'
    and e.status in ('active', 'on_leave') and p.work_email is not null),
g as (
  select h.email, r.role_code, r.scope, coalesce(r.org_unit_id, h.supervisory_org_id) as org
  from role_assignment r join holder h using (position_id)
  where r.valid_during @> date '{AS_OF}' and r.scope in ('org', 'org_subtree')),
-- each slice in each month it touches, with the part of the month it covers, never past the run date
piece as (
  select a.id, a.employment_id, m.m, a.supervisory_org_id,
         a.valid_during * daterange(m.m, (m.m + interval '1 month')::date) * daterange(null, date '{AS_OF}', '[]') as covers
  from assignment a join months m on a.valid_during && daterange(m.m, (m.m + interval '1 month')::date)
  where upper_inf(a.recorded_during) and lower(a.valid_during) <= date '{AS_OF}'),
po as (
  select id, employment_id, m, supervisory_org_id as org from piece where supervisory_org_id is not null
  union
  select p.id, p.employment_id, p.m, o.org_unit_id
  from piece p join org_assignment o on o.employment_id = p.employment_id and upper_inf(o.recorded_during)
   and o.valid_during @> (upper(p.covers) - 1))
select distinct g.email, g.role_code, po.employment_id, po.id, po.m,
       coalesce(e.termination_date + interval '24 months' <= date '{AS_OF}', false)
from g join po on (g.scope = 'org' and po.org = g.org)
               or (g.scope = 'org_subtree' and exists (select 1 from org_closure k
                                                       where k.ancestor_id = g.org and k.descendant_id = po.org))
join employment e on e.id = po.employment_id;""")
    want = {tuple(line.split(',')) for line in out.splitlines()}
    got = {(r[0], r[1], str(r[2]), str(r[3]), str(r[4]), 't' if r[5] else 'f') for r in gold.execute(
        'select viewer_email, role_code, employment_id, assignment_id, month_start, aged_out from scope_month_base').fetchall()}
    assert len(want) > 50000 and {'manager', 'hr_partner'} <= {w[1] for w in want}
    extra, missing = sorted(got - want), sorted(want - got)
    assert not extra and not missing, f'{len(extra)} extra (a leak), {len(missing)} missing; first: {(extra + missing)[:5]}'
    shown = {(r[0], r[1], str(r[2]), r[3]) for r in gold.execute(
        'select viewer_email, role_code, employment_id, slice_month_key from sec_scope_month').fetchall()}
    assert shown == {(w[0], w[1], w[2], int(w[3]) * 1000000 + int(w[4][:4]) * 100 + int(w[4][5:7])) for w in want if w[5] == 'f'}
    # whoever is in a viewer's scope today is in their dated scope for the run's month: the two tables agree
    today = {(r[0], r[1], str(r[2])) for r in gold.execute(
        'select viewer_email, role_code, employment_id from sec_scope where not full_history').fetchall()}
    this_month = {w[:3] for w in want if w[4] == AS_OF[:8] + '01'}
    assert today <= this_month, sorted(today - this_month)[:5]
