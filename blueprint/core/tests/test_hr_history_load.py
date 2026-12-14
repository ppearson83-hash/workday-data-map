"""HR-015: load HR history as events, sync during a parallel run, and gate cutover per domain (blueprint/hr/load,
core migration 0073).

The fixture is built here, never committed: the core seed (fictional people) stands in for the tenant, 30 of its
workers get a past (blueprint/hr/load/fixture/history.sql), and the staging run written from it is the source extract.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_hr_history_load.py -q
The tests run in file order: each step of the parallel run builds on the one before.
"""
import datetime as dt
import decimal
import json
import os
import random
import subprocess
import sys
import uuid

import pytest

from test_core import ROOT, run

pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')
LOAD = os.path.join(ROOT, 'blueprint', 'hr', 'load')
MIGRATE = os.path.join(ROOT, 'blueprint', 'core', 'migrate.sh')
PASSWORD = 'hr015-test-only'
AS_OF = '2026-12-01'
DATES = [dt.date(2025, 1, 15), dt.date(2025, 6, 16), dt.date(2026, 3, 2)]   # three historic dates, each in another version
ALL = 'core_hr,absence,compensation'


def as_login(user):
    return {**os.environ, 'PGPASSWORD': PASSWORD} if user else None


def psql(db, q, user=None, check=True):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *(['-U', user] if user else []),
                        '-d', db, '-f', '-'], input=q, capture_output=True, text=True, env=as_login(user))
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    return r


def load(env, run_dir, out, user=None, extra=()):
    r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(run_dir), '--out', str(env['tmp'] / out),
                        '--history', '--apply', '--run-by', 'test', *extra, *(['-U', user] if user else []), '-d', env['tgt']],
                       capture_output=True, text=True, cwd=ROOT, env=as_login(user))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def reconcile(env, run_dir, out, record=False):
    r = subprocess.run([sys.executable, os.path.join(LOAD, 'reconcile.py'), '--run', str(run_dir), '--controls',
                        str(run_dir / 'controls.csv'), '--out', str(env['tmp'] / out), '--domains', ALL,
                        *(['--record'] if record else []), '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode in (0, 1), r.stderr
    return r.returncode, json.loads((env['tmp'] / out / 'reconciliation.json').read_text())


def gate(env, user=None):
    rows = psql(env['tgt'], "select domain || '|' || state || '|' || unexplained || '|' || reason from cutover_gate()", user=user)
    return {x.split('|')[0]: x.split('|')[1:] for x in rows.splitlines()}


def as_person(env, auth_uid, q, agent=None, check=True):
    claims = json.dumps({'sub': auth_uid, **({'via_agent': agent} if agent else {})})
    return psql(env['tgt'], f"begin; set local role {env['app']}; set local request.jwt.claims = '{claims}';\n{q};\ncommit;", check=check)


def dec(v):
    return None if v is None else decimal.Decimal(v)


def table(run_dir, name):
    import pyarrow.parquet as pq
    return pq.read_table(run_dir / 'core' / f'{name}.parquet').to_pylist()


def extract_on(run_dir, on):
    """What the source extract says on a date, per employment Workday id: job profile code, team and cost centre by
    Workday id, base pay. Read from the staged files, not from any database."""
    wid = {(r['object'], r['internal_id']): r['external_id'] for r in table(run_dir, 'external_ref') if r['system'] == 'workday'}
    job = {r['id']: r['code'] for r in table(run_dir, 'job_profile')}
    valid = lambda r: (r['recorded_during_to'] is None and (r['valid_during_from'] is None or r['valid_during_from'] <= on)
                       and (r['valid_during_to'] is None or on < r['valid_during_to']))
    out = {}
    for r in table(run_dir, 'assignment'):
        if valid(r):
            out[wid['employment', r['employment_id']]] = {'job': job.get(r['job_profile_id']), 'fte': dec(r['fte']), 'cost_centre': None, 'pay': None,
                                                          'team': wid.get(('organization', r['supervisory_org_id']))}
    for r in table(run_dir, 'org_assignment'):
        if valid(r) and r['org_type'] == 'cost_center' and wid['employment', r['employment_id']] in out:
            out[wid['employment', r['employment_id']]]['cost_centre'] = wid['organization', r['org_unit_id']]
    for r in table(run_dir, 'compensation'):
        if valid(r) and r['component'] == 'base' and wid['employment', r['employment_id']] in out:
            out[wid['employment', r['employment_id']]]['pay'] = decimal.Decimal(r['amount'])
    return out


def target_on(env, on):
    rows = psql(env['tgt'], f"""
      select json_agg(json_build_object('wid', r.external_id, 'job', j.code, 'fte', h.fte::text, 'team', t.external_id,
               'cost_centre', c.external_id, 'pay', (select p.amount::text from compensation p
                  where p.employment_id = h.employment_id and p.component = 'base' and p.valid_during @> date '{on}'
                    and upper_inf(p.recorded_during))))
      from rpt_headcount_on(date '{on}', now()) h
      join external_ref r on r.system = 'workday' and r.object = 'employment' and r.internal_id = h.employment_id
      left join job_profile j on j.id = h.job_profile_id
      left join external_ref t on t.system = 'workday' and t.object = 'organization' and t.internal_id = h.supervisory_org_id
      left join external_ref c on c.system = 'workday' and c.object = 'organization' and c.internal_id = h.cost_center_id""")
    return {x['wid']: {'job': x['job'], 'fte': dec(x['fte']), 'team': x['team'], 'cost_centre': x['cost_centre'],
                       'pay': dec(x['pay'])} for x in json.loads(rows)}


def write_run(env, name, run_id):
    """A new extract from the source as it is now (what build.sh does after the seed), with its controls."""
    out = env['tmp'] / name
    subprocess.run([sys.executable, '-m', 'staging.writer', '--schema', 'core', '--run-id', run_id, '--out', str(out),
                    '--as-of', AS_OF, '--source', 'synthetic:blueprint/core/seed/seed.sql', '-d', env['src']],
                   check=True, capture_output=True, cwd=ROOT)
    r = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', env['src'], '-v', f'as_of={AS_OF}', '-v', 'time_off=1',
                        '-f', os.path.join(LOAD, 'fixture', 'controls.sql')], check=True, capture_output=True, text=True)
    (out / 'controls.csv').write_text(r.stdout)
    return out


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('hr015')
    tag = uuid.uuid4().hex[:8]
    src, tgt, loader, app = f'hr015_src_{tag}', f'hr015_tgt_{tag}', f'hr015_load_{tag}', f'hr015_app_{tag}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {src}', '-c', f'create database {tgt}')
    try:
        subprocess.run(['bash', os.path.join(LOAD, 'fixture', 'build.sh'), str(tmp / 'run'), '-d', src, '--history',
                        '--as-of', AS_OF], check=True, capture_output=True, cwd=ROOT)
        run(MIGRATE, '-d', tgt)
        psql(tgt, f"""create role {loader} login password '{PASSWORD}'; grant core_loader, core_hr_loader to {loader};
                   create role {app} login password '{PASSWORD}'; grant core_app to {app};""")
        e = {'tmp': tmp, 'run': tmp / 'run', 'src': src, 'tgt': tgt, 'loader': loader, 'app': app}
        e['before'] = gate(e)
        e['first'] = load(e, e['run'], 'first', user=loader)
        yield e
    finally:
        for d in (src, tgt):
            run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {d} with (force)', check=False)
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop role if exists {loader}', '-c', f'drop role if exists {app}', check=False)


def test_the_as_of_query_at_three_historic_dates_equals_the_source_extract_for_20_workers(env):
    # The workers with a past: those the extract gives more than one job version.
    wid = {r['internal_id']: r['external_id'] for r in table(env['run'], 'external_ref') if r['object'] == 'employment'}
    versions = {}
    for r in table(env['run'], 'assignment'):
        if r['recorded_during_to'] is None:
            versions[r['employment_id']] = versions.get(r['employment_id'], 0) + 1
    with_past = sorted(wid[e] for e, n in versions.items() if n == 3)
    assert len(with_past) >= 30
    sample = random.Random(15).sample(with_past, 20)
    seen = set()
    for on in DATES:
        source, target = extract_on(env['run'], on), target_on(env, on)
        for w in sample:
            assert target[w] == source[w], (w, on)
            seen.add((source[w]['job'], source[w]['team'], source[w]['pay']))
        # And nobody else differs on that date either.
        assert {w: target.get(w) for w in source if w in target} == {w: source[w] for w in source if w in target}
    assert len(seen) > 20, 'the three dates show different jobs, teams and pay'


def test_every_version_and_leave_line_hangs_on_a_history_event_dated_the_day_it_started(env):
    s = env['first']
    assert s['history'] and s['history_events'] > 236
    for t in ('assignment', 'org_assignment', 'compensation'):
        assert psql(env['tgt'], f"""select count(*) filter (where e.event_type = 'migration.history' and e.effective_date = lower(v.valid_during)
                                                     and e.subject_id = v.employment_id and e.actor_service = 'load'
                                                     and e.load_batch_id = v.load_batch_id) || ' of ' || count(*)
                                    from {t} v join event_log e on e.id = v.event_id""").split(' of ')[0] == str(s['tables'][t]['inserted']), t
    assert psql(env['tgt'], """select count(*) from leave_ledger l join event_log e on e.id = l.event_id
                               where e.event_type = 'migration.history' and e.effective_date = l.effective_date""") == str(s['tables']['leave_ledger']['inserted'])
    # A past absence keeps its own date (0030 would have dated it today), and plan lines keep their type.
    assert psql(env['tgt'], "select count(*) || ' ' || sum(days) from leave_ledger where effective_date = date '2025-08-11' and entry_type = 'adjustment'") == '30 -630.00'
    assert psql(env['tgt'], "select count(*) from leave_ledger where effective_date = date '2025-01-01' and entry_type = 'grant'") == '30'
    assert psql(env['tgt'], "select count(*) from leave_balance_check()") == '0'


def test_a_bulk_history_load_starts_no_process_and_notifies_nobody(env):
    assert psql(env['tgt'], """select (select count(*) from bp_instance) || ' ' || (select count(*) from bp_task) || ' ' ||
                                      (select count(*) from outbox)""") == '0 0 0'
    assert psql(env['tgt'], "select string_agg(distinct event_type, ',' order by event_type) from event_log") \
        == 'migration.history,migration.snapshot,person.detail.changed'


def test_the_gate_is_closed_until_a_domain_is_reconciled_and_open_when_nothing_differs(env):
    assert {d: v[0] for d, v in env['before'].items()} == {'core_hr': 'closed', 'absence': 'closed', 'compensation': 'closed'}
    assert env['before']['absence'][2] == 'not reconciled yet'
    rc, report = reconcile(env, env['run'], 'first', record=True)
    assert rc == 0 and report['counts']['unexplained'] == 0
    # Time-off balances: one line per employment and plan, each equal to the source's.
    balances = [x for x in report['lines'] if x['metric'] == 'time_off_balance']
    assert len(balances) == 233 and all(x['status'] == 'match' for x in balances)
    assert {d: v[0] for d, v in gate(env).items()} == {'core_hr': 'open', 'absence': 'open', 'compensation': 'open'}
    # The loader login reads the gate; the stored rows carry no figure.
    assert gate(env, user=env['loader'])['absence'][0] == 'open'
    assert psql(env['tgt'], "select string_agg(column_name, ',' order by ordinal_position) from information_schema.columns where table_name = 'cutover_difference'") == 'id,reconciliation_id,metric,key'


def test_a_second_run_of_the_same_extract_writes_nothing(env):
    s = load(env, env['run'], 'second', user=env['loader'])
    assert s['history_events'] == 0 and s['snapshot_events'] == 0
    assert all(t['inserted'] == 0 and t['updated'] == 0 for t in s['tables'].values()), s['tables']
    assert gate(env)['core_hr'][0] == 'open', 'a sync that changed nothing leaves the gate as it was'


def test_a_reconciliation_that_compared_nothing_leaves_the_gate_closed(env):
    tgt = env['tgt']
    mark = psql(tgt, 'select cutover_load_mark()')
    assert int(mark) == env['first']['load_batch'], 'the second run wrote no row, so the first batch is still the mark'
    # No line of the domain on either side: nothing was compared, so nothing was shown to agree.
    psql(tgt, f"select cutover_record('absence', 'hr-load-empty', date '{AS_OF}', 0, '[]', repeat('0', 64), {mark})")
    g = gate(env)
    assert g['absence'] == ['closed', '0', 'nothing reconciled: the last reconciliation compared no lines']
    assert g['core_hr'][0] == 'open' and g['compensation'][0] == 'open'
    rc, report = reconcile(env, env['run'], 'after-empty', record=True)
    assert rc == 0 and report['seen_load_batch'] == int(mark)
    assert gate(env)['absence'] == ['open', '0', 'reconciled with no difference']
    # The three domains of one reconcile.py run are recorded together, each with the batch the totals included.
    assert psql(tgt, """select count(*) || ' ' || count(distinct recorded_at) || ' ' || count(distinct seen_load_batch) || ' ' || min(seen_load_batch)
                        from cutover_reconciliation where id > (select max(id) from cutover_reconciliation where run_id = 'hr-load-empty')""") \
        == f'3 1 1 {mark}'


def test_a_reconciliation_is_refused_while_a_load_is_under_way(env):
    tgt, loader = env['tgt'], env['loader']
    mark = psql(tgt, 'select cutover_load_mark()')
    before = psql(tgt, 'select count(*) from cutover_reconciliation')
    record = f"select cutover_record('absence', 'hr-load-busy', date '{AS_OF}', 5, '[]', repeat('0', 64), {mark})"
    # A load in flight: load.py holds the 'hr-load' lock from before it opens its batch until it commits.
    busy = subprocess.Popen(['psql', '-X', '-q', '-A', '-t', '-d', tgt, '-f', '-'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        busy.stdin.write("begin;\nselect pg_advisory_xact_lock(hashtext('hr-load'));\nselect 'held';\n")
        busy.stdin.flush()
        while busy.stdout.readline().strip() != 'held':
            pass
        r = psql(tgt, record, check=False)
        assert r.returncode != 0 and 'an HR load is running' in r.stderr, r.stderr
        # reconcile.py records all the domains or none: the report is written, nothing reaches the gate.
        r = subprocess.run([sys.executable, os.path.join(LOAD, 'reconcile.py'), '--run', str(env['run']), '--controls',
                            str(env['run'] / 'controls.csv'), '--out', str(env['tmp'] / 'busy'), '--domains', ALL, '--record',
                            '-d', tgt], capture_output=True, text=True, cwd=ROOT)
        assert r.returncode != 0 and 'nothing recorded' in r.stderr and 'an HR load is running' in r.stderr, r.stderr
    finally:
        busy.stdin.write('rollback;\n')
        busy.stdin.close()
        busy.wait(timeout=30)
    # A batch opened and left open (a load run by hand, in several transactions).
    batch = psql(tgt, "select core_open_load_batch('left open', 'synthetic:test')", user=loader)
    r = psql(tgt, record, check=False)
    assert r.returncode != 0 and f'load batch {batch} is open' in r.stderr, r.stderr
    psql(tgt, f"select set_config('core.load_batch', '{batch}', false); select core_close_load_batch();", user=loader)
    # A batch that never wrote a row cannot be named as seen.
    r = psql(tgt, record.replace(f', {mark})', f', {batch})'), check=False)
    assert r.returncode != 0 and f'no load batch {batch} has written rows' in r.stderr, r.stderr
    assert psql(tgt, 'select count(*) from cutover_reconciliation') == before
    assert gate(env)['absence'][0] == 'open', 'a batch that wrote nothing leaves the gate as it was'


def test_a_balance_that_differs_is_listed_by_person_and_the_next_sync_puts_it_right(env):
    tgt = env['tgt']
    w = psql(tgt, """select r.external_id || ' ' || r.internal_id from external_ref r join leave_ledger l on l.employment_id = r.internal_id
                     where r.object = 'employment' order by 1 limit 1""").split(' ')
    # The target posts a line of its own that the source does not have.
    psql(tgt, f"""insert into leave_ledger (employment_id, plan_code, entry_type, days, effective_date, note)
                  values ('{w[1]}', 'ANNUAL', 'adjustment', 1, date '2026-05-05', 'entered in the target by mistake')""")
    rc, report = reconcile(env, env['run'], 'balance')
    bad = [x for x in report['lines'] if x['status'] != 'match']
    assert rc == 1 and [(x['metric'], x['key'], x['difference']) for x in bad] == [('time_off_balance', f'{w[0]} ANNUAL', '1.00')]
    # A reconciliation reads the target now (mark: the last batch whose rows it can see) ...
    mark = psql(tgt, 'select cutover_load_mark()')
    s = load(env, env['run'], 'balance-sync', user=env['loader'])
    assert s['tables']['leave_ledger']['inserted'] == 1 and s['load_batch'] > int(mark)
    assert psql(tgt, f"select string_agg(days::text, ',' order by id) from leave_ledger where employment_id = '{w[1]}' and effective_date = date '2026-05-05'") == '1.00,-1.00'
    stale = ['closed', '0', 'an HR load wrote rows after the last reconciliation: reconcile again']
    assert gate(env)['absence'] == stale
    # ... and is recorded only after the load committed. It is the newer row by the clock, and the load's finished_at
    # (the start of its transaction) is before it, but it did not see the load's rows: the gate stays closed. The same
    # holds for an old report recorded again.
    rid = psql(tgt, f"select cutover_record('absence', 'hr-load-stale', date '{AS_OF}', 233, '[]', repeat('0', 64), {mark})")
    assert psql(tgt, f"""select r.recorded_at > (select max(b.finished_at) from load_batch b), r.seen_load_batch
                         from cutover_reconciliation r where r.id = {rid}""") == f't|{mark}'
    assert gate(env)['absence'] == stale
    assert psql(tgt, "select payload ->> 'seen_load_batch' from event_log where event_type = 'cutover.reconciled' order by id desc limit 1") == mark
    # Nor does a reconciliation that names no batch open it once a load has written rows.
    psql(tgt, f"select cutover_record('absence', 'hr-load-stale', date '{AS_OF}', 233, '[]', repeat('0', 64), null)")
    assert gate(env)['absence'] == stale
    rc, report = reconcile(env, env['run'], 'balance-after', record=True)
    assert rc == 0 and report['seen_load_batch'] == s['load_batch'] and gate(env)['absence'][0] == 'open'


def test_a_source_change_closes_the_gate_until_signed_off_or_synced(env):
    tgt = env['tgt']
    changed = psql(env['src'], open(os.path.join(LOAD, 'fixture', 'change.sql')).read())
    run2 = write_run(env, 'run2', 'hr-load-sync-2')
    rc, report = reconcile(env, run2, 'sync-before', record=True)
    bad = {(x['metric'], x['key']) for x in report['lines'] if x['status'] != 'match'}
    assert rc == 1 and ('time_off_balance', f'{changed} ANNUAL') in bad
    assert {m for m, _ in bad} == {'headcount_by_supervisory_org', 'fte_by_supervisory_org', 'base_pay_by_grade', 'time_off_balance'}
    g = gate(env)
    assert [g[d][0] for d in ('core_hr', 'absence', 'compensation')] == ['closed'] * 3
    assert g['absence'][1:] == ['1', '1 of 1 differences not signed off'] and g['core_hr'][1] == '4'

    # Three people in the target: two HR admins for the whole company and someone with no role.
    people = psql(tgt, f"""select string_agg(p.id || ' ' || a.position_id, ',' order by e.worker_number)
        from (select * from employment where status = 'active' order by worker_number limit 3) e
        join person p on p.id = e.person_id
        join assignment a on a.employment_id = e.id and a.valid_during @> current_date and upper_inf(a.recorded_during)""").split(',')
    uids = []
    for i, item in enumerate(people):
        person, position = item.split(' ')
        uids.append(str(uuid.uuid4()))
        psql(tgt, f"update person set auth_user_id = '{uids[-1]}' where id = '{person}'")
        if i < 2:
            psql(tgt, f"insert into role_assignment (position_id, role_code, scope) values ('{position}', 'hr_admin', 'all')")
    first_admin, admin, nobody = uids
    psql(tgt, f"update load_batch set run_by_person_id = '{people[0].split(' ')[0]}' where id = {env['first']['load_batch']}")
    diff = as_person(env, admin, "select difference_id from cutover_differences('absence')")
    sign = f"select cutover_sign_off({diff}, 'One day entered in Workday after the extract was taken')"
    for who, agent, why in [(nobody, None, 'only an HR admin'), (admin, 'test-agent', 'an agent session cannot'),
                            (first_admin, None, 'you ran an HR load')]:
        r = as_person(env, who, sign, agent=agent, check=False)
        assert r.returncode != 0 and why in r.stderr, r.stderr
    r = as_person(env, admin, f"select cutover_sign_off({diff}, 'too short')", check=False)
    assert r.returncode != 0 and '10 to 500 characters' in r.stderr
    assert as_person(env, nobody, "select * from cutover_gate()", check=False).returncode != 0
    assert as_person(env, nobody, "select cutover_load_mark()", check=False).returncode != 0
    assert as_person(env, nobody, "select count(*) from cutover_difference", check=False).returncode != 0
    as_person(env, admin, sign)
    # Stored with the person, the date and the reason, and in the audit chain.
    assert psql(tgt, f"""select s.signed_by = (select id from person where auth_user_id = '{admin}'), s.signed_on = current_date, s.reason,
                                e.event_type, e.actor_person_id = s.signed_by, e.via_agent is null
                         from cutover_signoff s join event_log e on e.id = s.event_id where s.difference_id = {diff}""") \
        == 't|t|One day entered in Workday after the extract was taken|cutover.signed_off|t|t'
    g = gate(env)
    assert g['absence'] == ['open', '0', 'reconciled: 1 differences, each signed off'] and g['compensation'][0] == 'closed'
    assert 'already signed off' in as_person(env, admin, sign, check=False).stderr
    for q in ("update cutover_signoff set reason = 'changed afterwards'", 'delete from cutover_difference', 'truncate cutover_reconciliation cascade'):
        r = psql(tgt, q, check=False)
        assert r.returncode != 0 and 'append-only' in r.stderr, q

    # The next sync brings the change over: the gate closes until the domains are reconciled again, at zero.
    s = load(env, run2, 'sync', user=env['loader'])
    assert s['tables']['compensation']['updated'] == 4 and s['tables']['assignment']['updated'] == 4 and s['tables']['leave_ledger']['inserted'] == 1
    assert gate(env)['absence'][0] == 'closed'
    assert as_person(env, admin, sign.replace(str(diff), str(int(diff))), check=False).returncode != 0
    on = dt.date(2026, 11, 16)
    source, target = extract_on(run2, on), target_on(env, on)
    assert target[changed] == source[changed] and target[changed] != target_on(env, dt.date(2026, 10, 1))[changed]
    # What was known before the sync is still there, closed in recorded time.
    assert psql(tgt, f"""select count(*) from compensation c join external_ref r on r.internal_id = c.employment_id
                         where r.external_id = '{changed}' and not upper_inf(c.recorded_during)""") == '3'
    rc, report = reconcile(env, run2, 'sync-after', record=True)
    assert rc == 0 and report['counts']['unexplained'] == 0
    assert {d: v[0] for d, v in gate(env).items()} == {'core_hr': 'open', 'absence': 'open', 'compensation': 'open'}
    # A difference of an earlier reconciliation can no longer be signed.
    old = psql(tgt, "select min(d.id) from cutover_difference d left join cutover_signoff s on s.difference_id = d.id where s.id is null")
    r = as_person(env, admin, f"select cutover_sign_off({old}, 'Signing an old difference after the fact')", check=False)
    assert r.returncode != 0 and 'earlier reconciliation' in r.stderr
    assert psql(tgt, "select count(*) from bp_task") == '0' and psql(tgt, "select count(*) from outbox") == '0'


def test_only_the_hr_loader_reaches_the_history_functions_and_only_inside_its_scope(env):
    tgt, loader, app = env['tgt'], env['loader'], env['app']
    opened = "select core_open_load_batch('leak test', 'synthetic:test') \\gset\n"
    emp = psql(tgt, "select internal_id from external_ref where object = 'employment' order by 1 limit 1")
    for q in (f"select hr_load_history('compensation', '{{\"employment_id\": \"{emp}\", \"component\": \"base\"}}', '[]')",
              f"select hr_load_leave('{emp}', 'ANNUAL', '[]')",
              "select cutover_record('absence', 'x', current_date, 0, '[]', repeat('0', 64), null)"):
        r = psql(tgt, q, user=app, check=False)
        assert r.returncode != 0 and 'permission denied' in r.stderr, r.stderr
    r = psql(tgt, f"select hr_load_leave('{emp}', 'ANNUAL', '[]')", user=loader, check=False)
    assert r.returncode != 0 and 'open a load batch first' in r.stderr
    r = psql(tgt, "select hr_load_history_event(1, gen_random_uuid(), current_date)", user=loader, check=False)
    assert r.returncode != 0 and 'permission denied' in r.stderr
    for t in ('cutover_reconciliation', 'cutover_difference', 'cutover_signoff', 'leave_ledger'):
        assert psql(tgt, f'select count(*) from {t}', user=loader, check=False).returncode != 0, t
    # An employment the application created (no Workday id) is out of reach, and so is a plan the target lacks.
    person = psql(tgt, """insert into person (public_id, preferred_name, legal_name)
      values ('P-APP-15', 'App Person', '{"given": "App", "family": "Person"}') returning id;""")
    own = psql(tgt, f"""insert into employment (person_id, worker_number, worker_type, status, hire_date, is_primary)
      values ('{person}', 'W-APP-15', 'employee', 'active', date '2026-01-05', true) returning id;""")
    line = '[{"entry_type": "grant", "days": "5", "effective_date": "2026-02-02"}]'
    for q, why in ((f"select hr_load_leave('{own}', 'ANNUAL', '{line}')", 'has no Workday id'),
                   (f"select hr_load_leave('{emp}', 'NO-SUCH-PLAN', '{line}')", 'no leave plan'),
                   (f"select hr_load_history('compensation', '{{\"employment_id\": \"{own}\", \"component\": \"base\"}}', '[]')", 'has no Workday id'),
                   (f"select hr_load_history('person', '{{\"employment_id\": \"{emp}\"}}', '[]')", 'not a versioned table')):
        r = psql(tgt, opened + q + ';', user=loader, check=False)
        assert r.returncode != 0 and why in r.stderr, r.stderr
    assert psql(tgt, f"select count(*) from leave_ledger where employment_id = '{own}'") == '0'


def test_nothing_from_a_run_is_committed():
    tracked = subprocess.run(['git', 'ls-files', 'blueprint/hr/load'], capture_output=True, text=True, cwd=ROOT).stdout.split()
    assert not [f for f in tracked if f.endswith(('.parquet', 'manifest.json', 'controls.csv', 'rejects.csv', 'reconciliation.json'))]
