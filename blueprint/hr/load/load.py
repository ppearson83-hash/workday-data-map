"""HR-008: load current-state HR data from a staging run (INT-029) into the blueprint core.

A Workday extract is written as a staging run first (the engine's per-table extracts, INT-019, or any source that
honours staging/README.md). This loader is the core's target adapter: it only reads the run folder.

    python3 blueprint/hr/load/load.py --run <staging run> --out <report dir> [--apply] [--run-by NAME] [psql args...]

What it does, in one transaction:
  1. Checks the manifest (contract version 1, each file's rows and sha256) and copies the in-scope tables into
     temporary stg_* tables, every value as text, untouched.
  2. Matches every entity row to the core by its Workday id: core.external_ref (system workday) from the run names
     the Workday id of each staged row; an id already in the target's external_ref maps to the same internal row,
     so a second run updates, never duplicates. A row with no Workday id is rejected.
  3. Rejects, with the reason, any row whose reference (person, employment, position, org unit, job profile, company,
     pay grade) is not in the extract or was itself rejected, repeating until nothing more falls out. Any row the
     database refuses (a check, a unique key) is rejected with the database's message. Nothing is dropped silently.
  4. Upserts the entity tables and replaces the open versions of assignment, org_assignment and compensation per
     employment when they differ from the staged ones (closing the old versions, never editing them). Each employment
     that changes gets one migration.snapshot event effective on the run's as-of date, which the new versions point at.
  5. Writes external_ref for every loaded row and closes the load batch.

Without --apply it is a dry run: everything runs and is counted, then rolled back. Writes <out>/load_summary.json
and <out>/rejects.csv (table, staging key, Workday id, reason). Rejects hold keys and reasons, never staged values.

The loader connects as the core's owner (like migrate.sh and seed.sh) and opens a load_batch naming who ran it and
from what. It never talks to Workday. A run built from tenant data stays outside this repository (SEC-003).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import decimal
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pyarrow.parquet as pq

SYSTEM = 'workday'

# Entity tables, in load order. object: the external_ref object naming the Workday id. fks: column -> table it
# points at (remapped through the id map). deferred: self or forward references set in a second pass. skip: columns
# the target owns and a load never brings (sign-in links, the target's own event links).
ENTITIES = [
    {'table': 'company', 'object': 'company', 'fks': {}, 'deferred': {'parent_id': 'company'}},
    {'table': 'org_unit', 'object': 'organization', 'fks': {'company_id': 'company'},
     'deferred': {'parent_id': 'org_unit', 'manager_position_id': 'position'}},
    {'table': 'job_profile', 'object': 'job_profile', 'fks': {}, 'codes': {'pay_grade': 'pay_grade'}},
    {'table': 'position', 'object': 'position',
     'fks': {'job_profile_id': 'job_profile', 'supervisory_org_id': 'org_unit', 'location_id': 'org_unit'}},
    {'table': 'person', 'object': 'worker', 'fks': {}, 'skip': {'auth_user_id', 'event_id'}},
    {'table': 'employment', 'object': 'employment', 'fks': {'person_id': 'person'}},
]
# Reference rows keyed by code, not by a Workday id.
CODED = [{'table': 'currency', 'key': 'code'}, {'table': 'pay_grade', 'key': 'code'}]
# Versioned (bitemporal) tables: the open versions per group are replaced as a set when they differ.
VERSIONED = [
    {'table': 'assignment', 'group': ['employment_id'],
     'fks': {'employment_id': 'employment', 'position_id': 'position', 'job_profile_id': 'job_profile',
             'supervisory_org_id': 'org_unit', 'manager_employment_id': 'employment', 'location_id': 'org_unit'}},
    {'table': 'org_assignment', 'group': ['employment_id', 'org_type'],
     'fks': {'employment_id': 'employment', 'org_unit_id': 'org_unit'}},
    {'table': 'compensation', 'group': ['employment_id', 'component'], 'fks': {'employment_id': 'employment'},
     'codes': {'pay_grade': 'pay_grade'}},
]
VERSION_SKIP = {'id', 'recorded_during', 'event_id', 'load_batch_id'}
IN_SCOPE = [e['table'] for e in ENTITIES] + [c['table'] for c in CODED] + [v['table'] for v in VERSIONED] + ['external_ref']


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def lit(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def read_manifest(run: Path) -> dict:
    m = json.loads((run / 'manifest.json').read_text())
    if m.get('contract_version') != 1:
        sys.exit(f'{run}: staging contract version {m.get("contract_version")} is not 1')
    core = m.get('schemas', {}).get('core')
    if not core:
        sys.exit(f'{run}: the run has no core schema')
    missing = [t for t in IN_SCOPE if t not in core['tables']]
    if missing:
        sys.exit(f'{run}: the run lacks {", ".join(missing)}')
    for t in IN_SCOPE:
        e = core['tables'][t]
        f = run / e['file']
        if sha256(f) != e['sha256']:
            sys.exit(f'{f}: sha256 does not match the manifest')
        if pq.ParquetFile(f).metadata.num_rows != e['rows']:
            sys.exit(f'{f}: row count does not match the manifest')
    return m


def text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return format(v, 'f')
    return str(v)


def stage(run: Path, manifest: dict, work: Path) -> tuple[list[str], dict]:
    """psql lines that create and fill stg_<table> (text columns) and the column info per table."""
    lines, info = [], {}
    core = manifest['schemas']['core']['tables']
    for t in IN_SCOPE:
        e = core[t]
        table = pq.read_table(run / e['file'])
        cols = table.column_names
        out = work / f'{t}.csv'
        with open(out, 'w', newline='') as f:
            w = csv.writer(f, quoting=csv.QUOTE_NOTNULL)
            for row in table.to_pylist():
                w.writerow([text(row[c]) for c in cols])
        lines.append(f'create temp table stg_{t} ({", ".join(q(c) + " text" for c in cols)});')
        lines.append(f"\\copy stg_{t} from {lit(str(out))} with (format csv)")
        info[t] = {c['name']: c for c in e['columns']}
    return lines, info


def target_columns(table: str, psql_args: list[str]) -> dict:
    out = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c',
                          f"""select coalesce(json_object_agg(a.attname, format_type(a.atttypid, a.atttypmod)), '{{}}')
                              from pg_attribute a where a.attrelid = 'public.{table}'::regclass and a.attnum > 0
                              and not a.attisdropped"""], check=True, capture_output=True, text=True).stdout.strip()
    return json.loads(out)


def expr(col: str, staged: dict, ttype: str, src: str = 'r') -> str:
    """The SQL for a target column from a staged row r (text values): ranges from <col>_from and <col>_to."""
    if ttype in ('daterange', 'tstzrange'):
        inner = 'date' if ttype == 'daterange' else 'timestamptz'
        return f'{ttype}({src}.{q(col + "_from")}::{inner}, {src}.{q(col + "_to")}::{inner})'
    return f'{src}.{q(col)}::{ttype}'


def remap(col: str, table: str, src: str = 'r') -> str:
    return (f"(select m.internal_id from idmap m where m.tbl = {lit(table)} "
            f"and m.staging_id = {src}.{q(col)}::uuid and not m.rejected)")


def build_sql(info: dict, targets: dict, as_of: str, run_id: str, run_by: str, source: str, apply: bool, out: Path) -> str:
    s = []
    s.append("""
create temp table idmap (tbl text, staging_id uuid, external_id text, internal_id uuid, existed boolean,
                         rejected boolean not null default false, primary key (tbl, staging_id));
create temp table rejects (tbl text, staging_key text, workday_id text, reason text);
create temp table stats (tbl text primary key, staged int default 0, inserted int default 0, updated int default 0,
                         unchanged int default 0, rejected int default 0);
create temp table snap (employment_id uuid primary key, event_id bigint);
""")
    s.append(f"select core_open_load_batch({lit(run_by)}, {lit(source)}) as batch \\gset")
    s.append(f"""
create function pg_temp.snapshot(p_emp uuid) returns bigint language plpgsql as $$
declare e bigint;
begin
  select event_id into e from snap where employment_id = p_emp;
  if e is null then
    insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, load_batch_id)
    values ('migration.snapshot', 'employment', p_emp, {lit(as_of)}::date,
            jsonb_build_object('run_id', {lit(run_id)}, 'source', 'staging',
                               'workday_id', (select external_id from idmap where tbl = 'employment' and internal_id = p_emp)),
            'load', core_current_load_batch())
    returning id into e;
    insert into snap values (p_emp, e);
  end if;
  return e;
end $$;
""")
    # 1. Id map for the entity tables, matched on the Workday id.
    for e in ENTITIES:
        t, obj = e['table'], e['object']
        s.append(f"""
insert into idmap (tbl, staging_id, external_id, internal_id, existed)
select {lit(t)}, s.id::uuid, x.external_id,
       coalesce(r.internal_id, case when exists (select 1 from {q(t)} t where t.id = s.id::uuid) then gen_random_uuid()
                                    else s.id::uuid end),
       r.internal_id is not null
from stg_{t} s
left join stg_external_ref x on x.system = {lit(SYSTEM)} and x.object = {lit(obj)} and x.internal_id = s.id
left join external_ref r on r.system = {lit(SYSTEM)} and r.object = {lit(obj)} and r.external_id = x.external_id;
insert into rejects select {lit(t)}, staging_id::text, null, 'no Workday id: the run has no external_ref row (workday, {obj}) for it'
from idmap where tbl = {lit(t)} and external_id is null;
update idmap set rejected = true where tbl = {lit(t)} and external_id is null;
insert into stats (tbl, staged) select {lit(t)}, count(*) from stg_{t};""")
    for c in CODED:
        s.append(f"insert into stats (tbl, staged) select {lit(c['table'])}, count(*) from stg_{c['table']};")
    # 2. References that do not resolve, until nothing more falls out.
    checks = []
    for e in ENTITIES:
        t = e['table']
        for col, ref in {**e['fks'], **e.get('deferred', {})}.items():
            if col not in info[t]:
                continue
            checks.append(f"""
    insert into rejects select {lit(t)}, s.id, m.external_id, '{col} points at {ref} ' || s.{q(col)} || ', which is not in the extract or was rejected'
    from stg_{t} s join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid and not m.rejected
    where s.{q(col)} is not null and {remap(col, ref, 's')} is null;
    get diagnostics n = row_count; total := total + n;
    update idmap m set rejected = true from rejects j where j.tbl = {lit(t)} and m.tbl = j.tbl and m.staging_id = j.staging_key::uuid and not m.rejected;""")
        for col, ref in e.get('codes', {}).items():
            checks.append(f"""
    insert into rejects select {lit(t)}, s.id, m.external_id, '{col} names {ref} ' || s.{q(col)} || ', which is not in the extract or the target'
    from stg_{t} s join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid and not m.rejected
    where s.{q(col)} is not null and not exists (select 1 from stg_{ref} g where g.code = s.{q(col)})
      and not exists (select 1 from {q(ref)} g where g.code = s.{q(col)});
    get diagnostics n = row_count; total := total + n;
    update idmap m set rejected = true from rejects j where j.tbl = {lit(t)} and m.tbl = j.tbl and m.staging_id = j.staging_key::uuid and not m.rejected;""")
    s.append('do $$ declare n int; total int; begin loop total := 0;' + ''.join(checks) +
             '\n  exit when total = 0; end loop; end $$;')
    # 3. Coded reference tables.
    for c in CODED:
        t, key = c['table'], c['key']
        cols = [k for k in info[t] if k in targets[t]]
        sets = [k for k in cols if k != key]
        s.append(f"""
do $$ declare r record; had boolean; n int; begin
  for r in select * from stg_{t} order by {q(key)} loop
    begin
      had := exists (select 1 from {q(t)} where {q(key)} = r.{q(key)});
      insert into {q(t)} ({', '.join(q(k) for k in cols)}) values ({', '.join(expr(k, info[t][k], targets[t][k]) for k in cols)})
      on conflict ({q(key)}) do update set {', '.join(f'{q(k)} = excluded.{q(k)}' for k in sets)}
      where ({', '.join(f'{q(t)}.{q(k)}' for k in sets)}) is distinct from ({', '.join(f'excluded.{q(k)}' for k in sets)});
      get diagnostics n = row_count;
      update stats set inserted = inserted + (n > 0 and not had)::int, updated = updated + (n > 0 and had)::int,
                       unchanged = unchanged + (n = 0)::int where tbl = {lit(t)};
    exception when others then
      insert into rejects values ({lit(t)}, r.{q(key)}, null, sqlerrm);
    end;
  end loop; end $$;""")

    def entity_pass(e, deferred_pass: bool):
        t = e['table']
        skip = e.get('skip', set())
        deferred = e.get('deferred', {})
        cols = [k for k in targets[t] if (k in info[t] or f'{k}_from' in info[t]) and k not in skip and k != 'id']
        if deferred_pass:
            cols = [k for k in cols if k in deferred]
            if not cols:
                return
        vals = []
        for k in cols:
            if k in e['fks'] or k in deferred:
                ref = e['fks'].get(k) or deferred[k]
                vals.append('null' if (k in deferred and not deferred_pass) else f'{remap(k, ref)}')
            else:
                vals.append(expr(k, info[t].get(k), targets[t][k]))
        upd = [k for k in cols if deferred_pass or k not in deferred]
        snap = "perform pg_temp.snapshot(r.iid);" if t == 'employment' else ''
        if deferred_pass:
            body = f"""
      update {q(t)} x set {', '.join(f'{q(k)} = v.{q(k)}' for k in cols)}
      from (select {', '.join(f'{v} as {q(k)}' for k, v in zip(cols, vals))}) v
      where x.id = r.iid and ({', '.join(f'x.{q(k)}' for k in cols)}) is distinct from ({', '.join(f'v.{q(k)}' for k in cols)});
      get diagnostics n = row_count;
      if n > 0 then insert into touched values ({lit(t)}, r.iid) on conflict do nothing; end if;"""
        else:
            # Update in place when the row is there (only when something differs), else insert. Not INSERT ... ON
            # CONFLICT: insert triggers (person details write an event) would fire for a row that is unchanged.
            body = f"""
      if exists (select 1 from {q(t)} x where x.id = r.iid) then
        update {q(t)} x set {', '.join(f'{q(k)} = v.{q(k)}' for k in upd)}
        from (select {', '.join(f'{val} as {q(k)}' for k, val in zip(cols, vals) if k in upd)}) v
        where x.id = r.iid and ({', '.join(f'x.{q(k)}' for k in upd)}) is distinct from ({', '.join(f'v.{q(k)}' for k in upd)});
      else
        insert into {q(t)} (id, {', '.join(q(k) for k in cols)}) values (r.iid, {', '.join(vals)});
      end if;
      get diagnostics n = row_count;
      if n > 0 then insert into touched values ({lit(t)}, r.iid) on conflict do nothing; {snap} end if;"""
        s.append(f"""
do $$ declare r record; n int; begin
  for r in select s.*, m.internal_id as iid, m.external_id as wid from stg_{t} s
           join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid where not m.rejected order by s.id loop
    begin{body}
    exception when others then
      update idmap set rejected = true where tbl = {lit(t)} and staging_id = r.id::uuid;
      insert into rejects values ({lit(t)}, r.id, r.wid, sqlerrm);
    end;
  end loop; end $$;""")

    s.append('create temp table touched (tbl text, id uuid, primary key (tbl, id));')
    by_name = {e['table']: e for e in ENTITIES}
    for t in ['company', 'org_unit', 'job_profile', 'position', 'person', 'employment']:
        entity_pass(by_name[t], False)
    for t in ['company', 'org_unit']:
        entity_pass(by_name[t], True)
    for e in ENTITIES:
        t = e['table']
        s.append(f"""update stats set
  rejected = (select count(*) from idmap where tbl = {lit(t)} and rejected),
  inserted = (select count(*) from touched x join idmap m on m.tbl = x.tbl and m.internal_id = x.id where x.tbl = {lit(t)} and not m.existed and not m.rejected),
  updated = (select count(*) from touched x join idmap m on m.tbl = x.tbl and m.internal_id = x.id where x.tbl = {lit(t)} and m.existed and not m.rejected)
where tbl = {lit(t)};
update stats set unchanged = staged - inserted - updated - rejected where tbl = {lit(t)};""")

    # 4. Versioned tables: the open versions of each group, replaced as a set when they differ.
    for v in VERSIONED:
        t = v['table']
        cols = [k for k in targets[t] if (k in info[t] or f'{k}_from' in info[t]) and k not in VERSION_SKIP]
        vals = [remap(k, v['fks'][k]) if k in v['fks'] else expr(k, info[t].get(k), targets[t][k]) for k in cols]
        key = 'r.' + q('id')
        fk_checks = ' or '.join(f"(r.{q(k)} is not null and {remap(k, ref)} is null)" for k, ref in v['fks'].items() if k in info[t])
        code_checks = ' or '.join(f"(r.{q(k)} is not null and not exists (select 1 from {q(ref)} g where g.code = r.{q(k)}))"
                                  for k, ref in v.get('codes', {}).items() if k in info[t])
        bad = ' or '.join(x for x in [fk_checks, code_checks] if x) or 'false'
        grp_target = ' and '.join(f"x.{q(g)} = v.{q(g)}" for g in v['group'])
        has_batch = 'load_batch_id' in targets[t]
        s.append(f"""
create temp table vv_{t} as
select s.id as staging_key, {', '.join(f'{val} as {q(k)}' for k, val in zip(cols, vals))}, ({bad}) as bad,
       (select string_agg(c, ', ') from (values {', '.join(f"(case when s.{q(k)} is not null and {remap(k, ref, 's')} is null then '{k} points at {ref} ' || s.{q(k)} || ', which is not in the extract or was rejected' end)" for k, ref in v['fks'].items() if k in info[t])}) z(c)) as why
from stg_{t} s cross join lateral (select s.*) r
where s.recorded_during_to is null;
insert into rejects select {lit(t)}, staging_key, null, coalesce(why, 'names a pay grade that is not in the extract or the target') from vv_{t} where bad;
insert into stats (tbl, staged, rejected) select {lit(t)}, count(*), count(*) filter (where bad) from vv_{t};
do $$ declare g record; n int; ev bigint; begin
  for g in select {', '.join(q(x) for x in v['group'])},
                  jsonb_agg(jsonb_build_object({', '.join(f"{lit(k)}, {q(k)}" for k in cols)}) order by lower(valid_during)) as staged,
                  count(*) as rows
           from vv_{t} where not bad group by {', '.join(q(x) for x in v['group'])} loop
    begin
      if g.staged = coalesce((select jsonb_agg(jsonb_build_object({', '.join(f"{lit(k)}, x.{q(k)}" for k in cols)}) order by lower(x.valid_during))
                              from {q(t)} x, (select {', '.join(f'g.{q(x)} as {q(x)}' for x in v['group'])}) v
                              where {grp_target} and upper_inf(x.recorded_during)), '[]') then
        update stats set unchanged = unchanged + g.rows where tbl = {lit(t)};
      else
        ev := pg_temp.snapshot(g.employment_id);
        update {q(t)} x set recorded_during = tstzrange(lower(x.recorded_during), now())
        from (select {', '.join(f'g.{q(x)} as {q(x)}' for x in v['group'])}) v
        where {grp_target} and upper_inf(x.recorded_during);
        get diagnostics n = row_count;
        insert into {q(t)} ({', '.join(q(k) for k in cols)}, event_id{', load_batch_id' if has_batch else ''})
        select {', '.join(q(k) for k in cols)}, ev{', core_current_load_batch()' if has_batch else ''} from vv_{t} w
        where not w.bad and {' and '.join(f'w.{q(x)} = g.{q(x)}' for x in v['group'])};
        update stats set inserted = inserted + (case when n = 0 then g.rows else 0 end),
                         updated = updated + (case when n > 0 then g.rows else 0 end) where tbl = {lit(t)};
      end if;
    exception when others then
      insert into rejects select {lit(t)}, staging_key, null, sqlerrm from vv_{t} w
      where not w.bad and {' and '.join(f'w.{q(x)} = g.{q(x)}' for x in v['group'])};
      update stats set rejected = rejected + g.rows where tbl = {lit(t)};
    end;
  end loop; end $$;""")

    # 5. external_ref for every loaded entity row, then close the batch.
    s.append(f"""
with ins as (
  insert into external_ref (system, object, external_id, internal_id)
  select {lit(SYSTEM)}, o.object, m.external_id, m.internal_id
  from idmap m join (values {', '.join(f'({lit(e["table"])}, {lit(e["object"])})' for e in ENTITIES)}) o(tbl, object) on o.tbl = m.tbl
  where not m.rejected and m.external_id is not null
  on conflict do nothing returning 1)
insert into stats (tbl, staged, inserted) select 'external_ref', (select count(*) from stg_external_ref), count(*) from ins;
update stats set unchanged = (select count(*) from idmap where not rejected and external_id is not null) - inserted,
                 rejected = (select count(*) from idmap where rejected and external_id is not null) where tbl = 'external_ref';
update load_batch set finished_at = now(),
  rows_written = (select coalesce(sum(inserted + updated), 0) from stats) where id = core_current_load_batch();
""")
    out_rejects = out / 'rejects.csv'
    s.append(f"\\copy (select tbl as table, staging_key, workday_id, reason from rejects order by 1, 2) to {lit(str(out_rejects))} with (format csv, header)")
    s.append(f"""select 'SUMMARY ' || json_build_object('run_id', {lit(run_id)}, 'as_of', {lit(as_of)}, 'applied', {str(apply).lower()},
  'load_batch', :batch, 'snapshot_events', (select count(*) from snap),
  'tables', (select json_object_agg(tbl, json_build_object('staged', staged, 'inserted', inserted, 'updated', updated,
                                                          'unchanged', unchanged, 'rejected', rejected)) from stats),
  'rejected', (select count(*) from rejects));""")
    s.append('commit;' if apply else 'rollback;')
    return '\n'.join(s)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path, help='the staging run folder (manifest.json and core/*.parquet)')
    ap.add_argument('--out', required=True, type=Path, help='folder for load_summary.json and rejects.csv')
    ap.add_argument('--apply', action='store_true', help='commit; without it the load runs and is rolled back')
    ap.add_argument('--run-by', default='hr-load', help='who ran it (recorded on the load batch)')
    args, psql_args = ap.parse_known_args(argv)
    manifest = read_manifest(args.run)
    args.out.mkdir(parents=True, exist_ok=True)
    as_of = manifest.get('as_of') or dt.date.today().isoformat()
    source = f"staging run {manifest['run_id']} ({manifest['schemas']['core'].get('source', 'unknown')})"
    with tempfile.TemporaryDirectory() as tmp:
        lines, info = stage(args.run, manifest, Path(tmp))
        targets = {t: target_columns(t, psql_args) for t in IN_SCOPE}
        sql = '\n'.join(['\\set ON_ERROR_STOP on', 'set client_min_messages = warning;', 'begin;', *lines,
                         build_sql(info, targets, as_of, manifest['run_id'], args.run_by, source, args.apply, args.out)])
        r = subprocess.run(['psql', '-X', '-q', '-A', '-t', *psql_args, '-f', '-'], input=sql, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'load failed:\n{r.stderr}')
    summary = json.loads(next(x for x in r.stdout.splitlines() if x.startswith('SUMMARY '))[8:])
    (args.out / 'load_summary.json').write_text(json.dumps(summary, indent=1, sort_keys=True) + '\n')
    print(json.dumps(summary, sort_keys=True))
    return summary


if __name__ == '__main__':
    main()
