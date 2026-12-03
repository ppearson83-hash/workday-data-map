"""HR-008: load current-state HR data from a Workday staging run and reconcile it (blueprint/hr/load).

The fixture is built here, never committed: the core seed (fictional people) stands in for the tenant, each row gets
a made-up Workday id, and the core staging run is written from it (blueprint/hr/load/fixture/build.sh). The loader
then loads that run into an empty core.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/core/tests/test_hr_load.py -q
"""
import csv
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
TABLES = ['person', 'employment', 'position', 'org_unit', 'company', 'job_profile', 'pay_grade', 'assignment',
          'org_assignment', 'compensation', 'external_ref', 'employment_status']


def psql(db, q):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', q],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def new_db(prefix):
    name = f'{prefix}_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    return name


def drop(name):
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


def load(run_dir, out, db, apply=True):
    r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(run_dir), '--out', str(out),
                        *(['--apply'] if apply else []), '--run-by', 'test', '-d', db],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def reconcile(run_dir, controls, out, db, explained=None):
    return subprocess.run([sys.executable, os.path.join(LOAD, 'reconcile.py'), '--run', str(run_dir), '--controls',
                           str(controls), '--out', str(out), *(['--explained', str(explained)] if explained else []),
                           '-d', db], capture_output=True, text=True, cwd=ROOT)


def counts(db):
    return psql(db, 'select ' + " || ',' || ".join(f'(select count(*) from {t})' for t in TABLES))


@pytest.fixture(scope='module')
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('hr008')
    src, tgt = new_db('hr008_src'), new_db('hr008_tgt')
    try:
        subprocess.run(['bash', os.path.join(LOAD, 'fixture', 'build.sh'), str(tmp / 'run'), '-d', src],
                       check=True, capture_output=True, cwd=ROOT)
        run(MIGRATE, '-d', tgt)
        yield {'tmp': tmp, 'run': tmp / 'run', 'src': src, 'tgt': tgt}
    finally:
        drop(src)
        drop(tgt)


def test_a_dry_run_counts_everything_and_writes_nothing(env):
    before = counts(env['tgt'])
    s = load(env['run'], env['tmp'] / 'dry', env['tgt'], apply=False)
    assert not s['applied'] and s['tables']['employment']['inserted'] == 236
    assert counts(env['tgt']) == before


def test_loading_twice_gives_the_same_rows_and_no_duplicates(env):
    first = load(env['run'], env['tmp'] / 'first', env['tgt'])
    after_first = counts(env['tgt'])
    assert first['tables']['person']['inserted'] == 234 and first['tables']['employment']['inserted'] == 236
    assert first['snapshot_events'] == 236
    second = load(env['run'], env['tmp'] / 'second', env['tgt'])
    assert counts(env['tgt']) == after_first
    assert second['snapshot_events'] == 0
    assert all(t['inserted'] == 0 and t['updated'] == 0 for t in second['tables'].values()), second['tables']
    # Matching is by external_ref: one row per Workday id, and no two Workday ids on one row.
    assert psql(env['tgt'], """select count(*) from (select internal_id, object from external_ref
                                group by 1, 2 having count(*) > 1) x""") == '0'
    # Every loaded row says which load and event brought it.
    assert psql(env['tgt'], """select count(*) from assignment a join event_log e on e.id = a.event_id
                                where e.event_type <> 'migration.snapshot' or a.load_batch_id is null""") == '0'
    assert psql(env['tgt'], "select string_agg(distinct actor_service, ',') from event_log where event_type = 'migration.snapshot'") == 'load'


def test_every_loaded_row_has_its_workday_id_and_a_sample_of_20_looks_up(env):
    for table, obj in [('person', 'worker'), ('employment', 'employment'), ('position', 'position'), ('org_unit', 'organization')]:
        assert psql(env['tgt'], f"""select count(*) from {table} t where not exists (select 1 from external_ref r
                                    where r.system = 'workday' and r.object = '{obj}' and r.internal_id = t.id)""") == '0', table
    # From Workday id to internal id, checked against the source by a natural key.
    keys = {'worker': ("person", "public_id"), 'employment': ("employment", "worker_number"),
            'position': ("position", "public_id"), 'organization': ("org_unit", "org_type || ':' || code")}
    wids = psql(env['src'], "select string_agg(object || ' ' || external_id, ',') from external_ref").split(',')
    random.Random(8).shuffle(wids)
    for item in wids[:20]:
        obj, wid = item.split(' ')
        table, key = keys.get(obj, (None, None))
        if not table:
            continue
        lookup = f"""select t.{key} from external_ref r join {table} t on t.id = r.internal_id
                     where r.system = 'workday' and r.object = '{obj}' and r.external_id = '{wid}'"""
        assert psql(env['tgt'], lookup) == psql(env['src'], lookup) != '', (obj, wid)


def test_rejected_rows_are_listed_with_the_reason_and_counted(env):
    s = load(env['run'], env['tmp'] / 'rejects', env['tgt'], apply=False)
    with open(env['tmp'] / 'rejects' / 'rejects.csv', newline='') as f:
        rows = list(csv.DictReader(f))
    assert s['rejected'] == len(rows) == 2
    reasons = {r['table']: r['reason'] for r in rows}
    assert 'no Workday id' in reasons['person']
    assert 'person_id points at person' in reasons['employment'] and 'not in the extract' in reasons['employment']
    assert s['tables']['employment']['rejected'] == 1 and s['tables']['person']['rejected'] == 1
    assert psql(env['tgt'], "select count(*) from employment where worker_number = 'W-REJECT-1'") == '0'


def test_a_change_closes_the_old_version_and_writes_one_snapshot_event(env):
    tgt = env['tgt']
    emp = psql(tgt, "select employment_id from assignment where upper_inf(recorded_during) and fte = 1 order by employment_id limit 1")
    psql(tgt, f"update assignment set fte = 0.5 where employment_id = '{emp}' and upper_inf(recorded_during)")
    s = load(env['run'], env['tmp'] / 'change', tgt)
    assert s['snapshot_events'] == 1 and s['tables']['assignment']['updated'] >= 1
    assert psql(tgt, f"""select string_agg(fte::text || ':' || upper_inf(recorded_during), ',' order by upper_inf(recorded_during))
                         from assignment where employment_id = '{emp}' and fte in (0.5, 1)""").endswith('1.00:true')
    assert psql(tgt, f"select count(*) from assignment where employment_id = '{emp}' and fte = 0.5 and not upper_inf(recorded_during)") == '1'


def test_matching_is_by_workday_id_not_by_the_staged_id(env, tmp_path):
    # A target that already holds one of the workers under its own id: the load updates that person, adds no second.
    tgt = new_db('hr008_match')
    try:
        run(MIGRATE, '-d', tgt)
        wid, staged = psql(env['src'], """select external_id || ' ' || internal_id from external_ref
                                          where object = 'worker' order by external_id limit 1""").split(' ')
        mine = str(uuid.uuid4())
        psql(tgt, f"""insert into person (id, public_id, preferred_name, legal_name)
                      values ('{mine}', 'P-OLD', 'Old Name', '{{"given": "Old", "family": "Name"}}');
                      insert into external_ref values ('workday', 'worker', '{wid}', '{mine}');""")
        load(env['run'], tmp_path, tgt)
        assert psql(tgt, f"select count(*) from person where id = '{staged}'") == '0'
        assert psql(tgt, f"select public_id from person where id = '{mine}'") == psql(env['src'], f"select public_id from person where id = '{staged}'")
        assert psql(tgt, f"select count(*) from employment where person_id = '{mine}'") == \
            psql(env['src'], f"select count(*) from employment where person_id = '{staged}'")
    finally:
        drop(tgt)


def test_the_reconciliation_shows_each_line_and_fails_on_an_unexplained_difference(env):
    tmp, tgt = env['tmp'], env['tgt']
    load(env['run'], tmp / 'rec', tgt)
    r = reconcile(env['run'], env['run'] / 'controls.csv', tmp / 'rec', tgt)
    assert r.returncode == 0, r.stdout + r.stderr
    report = json.loads((tmp / 'rec' / 'reconciliation.json').read_text())
    assert {x['metric'] for x in report['lines']} == {'headcount_by_supervisory_org', 'fte_by_supervisory_org', 'base_pay_by_grade'}
    assert report['load_rejects'] == 2 and all(x['status'] == 'match' for x in report['lines'])
    # Workday says one more person in one org: the line shows it and the run fails until someone explains it.
    rows = [r for r in csv.reader(open(env['run'] / 'controls.csv'))]
    hit = next(r for r in rows if r[0] == 'headcount_by_supervisory_org')
    hit[2] = str(int(hit[2]) + 1)
    bad = tmp / 'controls_off.csv'
    csv.writer(open(bad, 'w', newline='')).writerows(rows)
    r = reconcile(env['run'], bad, tmp / 'rec2', tgt)
    assert r.returncode == 1
    line = next(x for x in json.loads((tmp / 'rec2' / 'reconciliation.json').read_text())['lines']
                if x['metric'] == hit[0] and x['key'] == hit[1])
    assert line['status'] == 'unexplained' and line['difference'] == '-1'
    explained = tmp / 'explained.csv'
    explained.write_text(f'metric,key,reason\n{hit[0]},{hit[1]},worker on a rejected row (rejects.csv)\n')
    assert reconcile(env['run'], bad, tmp / 'rec3', tgt, explained).returncode == 0
    md = (tmp / 'rec3' / 'reconciliation.md').read_text()
    assert 'explained: worker on a rejected row' in md
    # A wildcard would hide a whole metric: it is refused, not applied.
    wild = tmp / 'wild.csv'
    wild.write_text(f'metric,key,reason\n{hit[0]},*,everything is fine\n')
    refused = reconcile(env['run'], bad, tmp / 'rec4', tgt, wild)
    assert refused.returncode != 0 and 'no *' in refused.stderr


def test_nothing_from_a_run_is_committed():
    # The fixture is generated; the load folder holds code only (SEC-003).
    for dirpath, _, files in os.walk(LOAD):
        for f in files:
            assert not f.endswith(('.parquet', '.csv', '.json')) or '__pycache__' in dirpath, os.path.join(dirpath, f)


def test_a_row_the_database_refuses_takes_what_depends_on_it_with_it(env, tmp_path):
    # The target already has a supervisory org with the same code under another id and no Workday id: the staged org
    # hits the unique key. Its positions, and the workers in them, are rejected too: nothing loads pointing at nothing.
    tgt = new_db('hr008_refuse')
    try:
        run(MIGRATE, '-d', tgt)
        org, code = psql(env['src'], """select o.id || ' ' || o.code from org_unit o where o.org_type = 'supervisory'
                                        and exists (select 1 from position p where p.supervisory_org_id = o.id)
                                        and not exists (select 1 from org_unit c where c.parent_id = o.id)
                                        order by o.code limit 1""").split(' ')
        psql(tgt, f"insert into org_unit (org_type, code, name) values ('supervisory', '{code}', 'Already here')")
        s = load(env['run'], tmp_path, tgt)
        assert s['attempts'] == 2
        rows = list(csv.DictReader(open(tmp_path / 'rejects.csv', newline='')))
        mine = [r for r in rows if r['table'] == 'org_unit' and r['staging_key'] == org]
        assert mine and mine[0]['reason'].startswith('refused by the database (23505, org_unit_org_type_code_key)')
        assert code not in mine[0]['reason']
        staged_positions = psql(env['src'], f"select count(*) from position where supervisory_org_id = '{org}'")
        # Its own positions at least (an org it manages through one of them goes too, and that org's positions).
        assert sum(1 for r in rows if r['table'] == 'position' and 'supervisory_org_id' in r['reason']) >= int(staged_positions)
        assert psql(tgt, f"select count(*) from org_unit where code = '{code}'") == '1'
        assert psql(tgt, "select count(*) from position where supervisory_org_id is null") == \
            psql(env['src'], "select count(*) from position where supervisory_org_id is null")
        # A worker loads whole: no person without their employments, no employment without its open assignment.
        assert psql(tgt, """select count(*) from person p join external_ref r on r.internal_id = p.id and r.object = 'worker'
                            where not exists (select 1 from employment e where e.person_id = p.id)""") == '0'
        assert psql(tgt, """select count(*) from employment e where not exists (select 1 from assignment a
                            where a.employment_id = e.id and upper_inf(a.recorded_during))""") == \
            psql(env['src'], """select count(*) from employment e where not exists (select 1 from assignment a
                                where a.employment_id = e.id and upper_inf(a.recorded_during))""")
        assert s['tables']['employment']['rejected'] > 1
        # One line per table and key, and the count is the lines.
        keys = [(r['table'], r['staging_key']) for r in rows]
        assert len(keys) == len(set(keys)) and s['rejected'] == len(rows)
    finally:
        drop(tgt)


def with_value(src, dst, table, column, value):
    # A copy of the run with one staged value replaced (the column becomes text), manifest rows and sha256 updated.
    import hashlib
    import shutil
    import pyarrow as pa
    import pyarrow.parquet as pq
    shutil.copytree(src, dst)
    m = json.loads((dst / 'manifest.json').read_text())
    entry = m['schemas']['core']['tables'][table]
    path = dst / entry['file']
    t = pq.read_table(path)
    values = [str(x) if x is not None else None for x in t.column(column).to_pylist()]
    values[0] = value
    i = t.column_names.index(column)
    t = t.set_column(i, pa.field(column, pa.string()), pa.array(values, pa.string()))
    pq.write_table(t, path)
    entry['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    (dst / 'manifest.json').write_text(json.dumps(m))
    return dst


def test_a_bad_staged_value_never_reaches_the_rejects_file_or_the_log(env, tmp_path):
    # uuid, date and number errors quote the bad input in double quotes: it is masked like a single-quoted one.
    secret = 'SECRET-NOT-A-DATE'
    tgt = new_db('hr008_mask')
    try:
        run(MIGRATE, '-d', tgt)
        bad = with_value(env['run'], tmp_path / 'run', 'employment', 'hire_date', secret)
        load(bad, tmp_path / 'out', tgt)
        text = (tmp_path / 'out' / 'rejects.csv').read_text()
        assert 'refused by the database (22007' in text and secret not in text
        assert secret not in (tmp_path / 'out' / 'load_summary.json').read_text()
        # A value that stops the whole run reports the error lines only, masked.
        worse = with_value(env['run'], tmp_path / 'run2', 'assignment', 'position_id', 'SECRET-NOT-A-UUID')
        r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(worse), '--out',
                            str(tmp_path / 'out2'), '--run-by', 'test', '-d', tgt], capture_output=True, text=True, cwd=ROOT)
        assert r.returncode and 'SECRET' not in r.stderr + r.stdout, r.stderr
    finally:
        drop(tgt)


def test_a_run_that_is_not_synthetic_is_refused_until_the_loader_role_exists(env, tmp_path):
    import shutil
    real = tmp_path / 'run'
    shutil.copytree(env['run'], real)
    m = json.loads((real / 'manifest.json').read_text())
    m['schemas']['core']['source'] = 'workday:engine'
    (real / 'manifest.json').write_text(json.dumps(m))
    r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(real), '--out', str(tmp_path / 'o'),
                        '--run-by', 'test', '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode and 'HR-028' in r.stderr, r.stderr


def test_a_run_id_or_date_that_is_not_plain_is_refused_before_anything_runs(env, tmp_path):
    import shutil
    bad = tmp_path / 'run'
    shutil.copytree(env['run'], bad)
    m = json.loads((bad / 'manifest.json').read_text())
    for field, value in [('run_id', "x$$; drop table person; --"), ('as_of', "2026-12-01'; --")]:
        (bad / 'manifest.json').write_text(json.dumps({**m, field: value}))
        r = subprocess.run([sys.executable, os.path.join(LOAD, 'load.py'), '--run', str(bad), '--out', str(tmp_path / 'o'),
                            '--run-by', 'test', '-d', env['tgt']], capture_output=True, text=True, cwd=ROOT)
        assert r.returncode and field in r.stderr, r.stderr
