"""HR-008: load current-state HR data from a staging run (INT-029) into the blueprint core.

A Workday extract is written as a staging run first (the engine's per-table extracts, INT-019, or any source that
honours staging/README.md). This loader is the core's target adapter: it only reads the run folder.

    python3 blueprint/hr/load/load.py --run <staging run> --out <report dir> --run-by NAME [--run-by-person UUID] [--apply]
        [psql args...]

What it does, in one transaction:
  1. Checks the manifest (contract version 1, each file's rows and sha256) and copies the in-scope tables into
     temporary stg_* tables, every value as text, untouched.
  2. Matches every entity row to the core by its Workday id: core.external_ref (system workday) from the run names
     the Workday id of each staged row; an id already in the target's external_ref maps to the same internal row,
     so a second run updates, never duplicates. A row with no Workday id is rejected.
  3. Rejects, with the reason, any row whose reference (person, employment, position, org unit, job profile, company,
     pay grade) is not in the extract or was itself rejected, repeating until nothing more falls out. A worker loads
     whole: a bad version rejects its employment, and a person left with no employment goes too. A row the database
     refuses (a check, a unique key) is rejected with its masked message; the transaction is rolled back and the run
     retried with that row rejected up front, so its dependants fall out as well. Nothing is dropped silently.
  4. Upserts the entity tables and replaces the open versions of assignment, org_assignment and compensation per
     employment when they differ from the staged ones (closing the old versions, never editing them). Each employment
     that changes gets one migration.snapshot event effective on the run's as-of date, which the new versions point at.
  5. Writes external_ref for every loaded row and closes the load batch.

Without --apply it is a dry run: everything runs and is counted, then rolled back. Writes <out>/load_summary.json
and <out>/rejects.csv (table, staging key, Workday id, reason). Rejects hold keys and reasons, never staged values.

The loader connects as a login granted core_hr_loader (HR-028), which has no table rights: it reads and writes the
core only through the hr_load_* functions (migration 0047), which keep to the migration's rows and record every write
in load_batch_row. Synthetic runs (fixture and demo) may also run as the owner. It opens a load_batch naming who ran
it and from what, under an advisory lock; the run id and as-of date are validated and passed as settings, never
pasted into SQL. It never talks to Workday. A run built from tenant data stays outside this repository (SEC-003).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import decimal
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from staging.location import LocationError, require_private_run  # noqa: E402
from staging.validate import ContractError, validate  # noqa: E402

SYSTEM = 'workday'

# Entity tables, in load order. object: the external_ref object naming the Workday id. fks: column -> table it
# points at (remapped through the id map). deferred: self or forward references set in a second pass. skip: columns
# the target owns and a load never brings (sign-in links, the target's own event links).
ENTITIES = [
    {'table': 'company', 'object': 'company', 'fks': {}, 'deferred': {'parent_id': 'company'}, 'skip': {'created_at'}},
    {'table': 'org_unit', 'object': 'organization', 'fks': {'company_id': 'company'},
     'deferred': {'parent_id': 'org_unit', 'manager_position_id': 'position'}, 'skip': {'created_at'}},
    {'table': 'job_profile', 'object': 'job_profile', 'fks': {}, 'codes': {'pay_grade': 'pay_grade'}},
    {'table': 'position', 'object': 'position',
     'fks': {'job_profile_id': 'job_profile', 'supervisory_org_id': 'org_unit', 'location_id': 'org_unit'}},
    {'table': 'person', 'object': 'worker', 'fks': {}, 'skip': {'auth_user_id', 'event_id', 'created_at'}},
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
MAX_ATTEMPTS = 10
NAME = re.compile(r'[a-z_][a-z0-9_]*')
RUN_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,99}')
# A database refusal names the SQLSTATE and constraint; single- or double-quoted values (uuid, date and number
# errors quote the bad input in double quotes) and "(col)=(value)" details are masked so the rejects file carries no
# staged value.
REASON = """create function pg_temp.refused(p_state text, p_constraint text, p_message text) returns text language sql as $f$
  select 'refused by the database (' || p_state || coalesce(', ' || nullif(p_constraint, ''), '') || '): '
         || regexp_replace(regexp_replace(regexp_replace(p_message, '\\([^)]*\\)=\\([^)]*\\)', '(...)=(...)', 'g'), '''[^'']*''', '''...''', 'g'), '"[^"]*"', '"..."', 'g')
$f$;"""
IN_SCOPE = [e['table'] for e in ENTITIES] + [c['table'] for c in CODED] + [v['table'] for v in VERSIONED] + ['external_ref']
# HR-015: a history load also brings the leave ledger.
HISTORY_SCOPE = IN_SCOPE + ['leave_ledger']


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


def read_manifest(run: Path, scope: list[str] = IN_SCOPE) -> dict:
    try:
        m = validate(run)   # INT-029: the one contract check
    except ContractError as e:
        sys.exit(f'staging: {e}')
    core = m.get('schemas', {}).get('core')
    if not core:
        sys.exit(f'{run}: the run has no core schema')
    missing = [t for t in scope if t not in core['tables']]
    if missing:
        sys.exit(f'{run}: the run lacks {", ".join(missing)}')
    for t in scope:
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


def stage(run: Path, manifest: dict, work: Path, scope: list[str] = IN_SCOPE) -> tuple[list[str], dict]:
    """psql lines that create and fill stg_<table> (text columns) and the column info per table."""
    lines, info = [], {}
    core = manifest['schemas']['core']['tables']
    for t in scope:
        e = core[t]
        table = pq.read_table(run / e['file'])
        cols = table.column_names
        bad = [c for c in cols if not NAME.fullmatch(c)]
        if bad:
            sys.exit(f'{e["file"]}: column names that are not plain identifiers: {bad}')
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


def login_kind(psql_args: list[str]) -> str:
    """hr_loader for a login that holds core_hr_loader and nothing above it; anything else is other."""
    out = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c',
                          """select case when r.rolsuper or r.rolbypassrls
                                           or pg_has_role(session_user, (select relowner from pg_class where oid = 'event_log'::regclass), 'usage')
                                           or pg_has_role(session_user, 'core_app', 'member') then 'other'
                                         when pg_has_role(session_user, 'core_hr_loader', 'member') then 'hr_loader'
                                         else 'other' end
                             from pg_roles r where r.rolname = session_user"""],
                         check=True, capture_output=True, text=True).stdout.strip()
    return out


def build_sql(info: dict, targets: dict, as_of: str, run_id: str, run_by: str, run_by_person: str | None,
              source: str, apply: bool, out: Path, prerejects: list[dict], history: bool = False) -> str:
    """The load as one psql script. prerejects: rows the database refused on an earlier attempt of this run
    ({tbl, key, reason}); they are rejected up front so whatever depends on them is rejected too."""
    s = [REASON]
    s.append("""
create temp table idmap (tbl text, staging_id uuid, external_id text, internal_id uuid, existed boolean,
                         rejected boolean not null default false, primary key (tbl, staging_id));
create temp table rejects (tbl text, staging_key text, workday_id text, reason text, refused boolean not null default false,
  seq bigserial);
create temp table stats (tbl text primary key, staged int default 0, inserted int default 0, updated int default 0,
                         unchanged int default 0, rejected int default 0);
create temp table snap (employment_id uuid primary key, event_id bigint);
create temp table touched (tbl text, id uuid, primary key (tbl, id));
create temp table prereject (tbl text, staging_key text, reason text);""")
    if prerejects:
        s.append('insert into prereject values ' +
                 ', '.join(f"({lit(p['tbl'])}, {lit(p['key'])}, {lit(p['reason'])})" for p in prerejects) + ';')
    # One load at a time; run id and as-of reach the function bodies as settings, never as text inside them.
    s.append('select pg_advisory_xact_lock(hashtext(\'hr-load\'));')
    s.append(f"select set_config('hr_load.run_id', {lit(run_id)}, true), set_config('hr_load.as_of', {lit(as_of)}, true);")
    person = f'{lit(run_by_person)}::uuid' if run_by_person else 'null'
    s.append(f"select core_open_load_batch({lit(run_by)}, {lit(source)}, {person}) as batch \\gset")
    s.append("""
create function pg_temp.snapshot(p_emp uuid) returns bigint language plpgsql as $$
declare e bigint;
begin
  select event_id into e from snap where employment_id = p_emp;
  if e is null then
    insert into event_log (event_type, subject_type, subject_id, effective_date, payload, actor_service, load_batch_id)
    values ('migration.snapshot', 'employment', p_emp, current_setting('hr_load.as_of')::date,
            jsonb_build_object('run_id', current_setting('hr_load.run_id'), 'source', 'staging',
                               'workday_id', (select external_id from idmap where tbl = 'employment' and internal_id = p_emp)),
            'load', core_current_load_batch())
    returning id into e;
    insert into snap values (p_emp, e);
  end if;
  return e;
end $$;""")
    # What the target already holds, read through the HR-028 functions (the loader has no table rights): the
    # migration's Workday ids, which staged ids are taken, the reference codes, and the open versions in scope.
    s.append("create temp table tgt_ref as select * from hr_load_refs();")
    s.append("create temp table tgt_taken (tbl text, id uuid, primary key (tbl, id));")
    for e in ENTITIES:
        t = e['table']
        s.append(f"insert into tgt_taken select {lit(t)}, x from hr_load_taken({lit(t)}, array(select id::uuid from stg_{t})) x;")
    s.append("create temp table tgt_codes (tbl text, code text, primary key (tbl, code));")
    for c in CODED:
        s.append(f"insert into tgt_codes select {lit(c['table'])}, x from hr_load_codes({lit(c['table'])}) x;")
    for v in VERSIONED:
        t = v['table']
        s.append(f"create temp table tgt_{t} as select * from jsonb_populate_recordset(null::{q(t)}, "
                 f"coalesce((select jsonb_agg(x) from hr_load_open_versions({lit(t)}) x), '[]'));")
    # 1. Id map for the entity tables, matched on the Workday id; rows refused on an earlier attempt are out.
    for e in ENTITIES:
        t, obj = e['table'], e['object']
        s.append(f"""
insert into idmap (tbl, staging_id, external_id, internal_id, existed)
select {lit(t)}, s.id::uuid, x.external_id,
       coalesce(r.internal_id, case when exists (select 1 from tgt_taken t where t.tbl = {lit(t)} and t.id = s.id::uuid) then gen_random_uuid()
                                    else s.id::uuid end),
       r.internal_id is not null
from stg_{t} s
left join stg_external_ref x on x.system = {lit(SYSTEM)} and x.object = {lit(obj)} and x.internal_id = s.id
left join tgt_ref r on r.object = {lit(obj)} and r.external_id = x.external_id;
insert into rejects (tbl, staging_key, workday_id, reason)
select {lit(t)}, staging_id::text, null, 'no Workday id: the run has no external_ref row (workday, {obj}) for it'
from idmap where tbl = {lit(t)} and external_id is null;
insert into rejects (tbl, staging_key, workday_id, reason)
select p.tbl, p.staging_key, m.external_id, p.reason from prereject p join idmap m on m.tbl = p.tbl and m.staging_id::text = p.staging_key
where p.tbl = {lit(t)} and m.external_id is not null;
update idmap m set rejected = true where tbl = {lit(t)} and (external_id is null
  or exists (select 1 from prereject p where p.tbl = m.tbl and p.staging_key = m.staging_id::text));
insert into stats (tbl, staged) select {lit(t)}, count(*) from stg_{t};""")
    for c in CODED:
        t, key = c['table'], c['key']
        s.append(f"""insert into stats (tbl, staged) select {lit(t)}, count(*) from stg_{t};
insert into rejects (tbl, staging_key, reason) select tbl, staging_key, reason from prereject where tbl = {lit(t)};""")

    # 2. References that do not resolve, until nothing more falls out. A worker loads whole or not at all: an
    #    employment goes when any of its open versions points at something missing, and a person whose every
    #    employment went goes too.
    mark = lambda t: (f"\n    get diagnostics n = row_count; total := total + n;"
                      f"\n    update idmap m set rejected = true from rejects j where j.tbl = {lit(t)} and m.tbl = j.tbl"
                      f" and m.staging_id::text = j.staging_key and not m.rejected;")
    coded_ok = lambda ref, val: (f"(exists (select 1 from stg_{ref} g where g.code = {val} and not exists (select 1 from prereject p"
                                 f" where p.tbl = {lit(ref)} and p.staging_key = g.code)) or exists (select 1 from tgt_codes g where g.tbl = {lit(ref)} and g.code = {val}))")
    checks = []
    for e in ENTITIES:
        t = e['table']
        for col, ref in {**e['fks'], **e.get('deferred', {})}.items():
            if col in info[t]:
                checks.append(f"""
    insert into rejects (tbl, staging_key, workday_id, reason)
    select {lit(t)}, s.id, m.external_id, '{col} points at {ref} ' || s.{q(col)} || ', which is not in the extract or was rejected'
    from stg_{t} s join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid and not m.rejected
    where s.{q(col)} is not null and {remap(col, ref, 's')} is null;""" + mark(t))
        for col, ref in e.get('codes', {}).items():
            if col in info[t]:
                checks.append(f"""
    insert into rejects (tbl, staging_key, workday_id, reason)
    select {lit(t)}, s.id, m.external_id, '{col} names {ref} ' || s.{q(col)} || ', which is not in the extract or the target'
    from stg_{t} s join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid and not m.rejected
    where s.{q(col)} is not null and not {coded_ok(ref, 's.' + q(col))};""" + mark(t))
    for v in VERSIONED:
        t = v['table']
        for col, ref in v['fks'].items():
            if col == 'employment_id' or col not in info[t]:
                continue
            checks.append(f"""
    insert into rejects (tbl, staging_key, workday_id, reason)
    select distinct on (m.staging_id) 'employment', m.staging_id::text, m.external_id,
           '{t} {col} points at {ref} ' || s.{q(col)} || ', which is not in the extract or was rejected (a worker loads whole)'
    from stg_{t} s join idmap m on m.tbl = 'employment' and m.staging_id = s.employment_id::uuid and not m.rejected
    where s.recorded_during_to is null and s.{q(col)} is not null and {remap(col, ref, 's')} is null;""" + mark('employment'))
        for col, ref in v.get('codes', {}).items():
            if col in info[t]:
                checks.append(f"""
    insert into rejects (tbl, staging_key, workday_id, reason)
    select distinct on (m.staging_id) 'employment', m.staging_id::text, m.external_id,
           '{t} {col} names {ref} ' || s.{q(col)} || ', which is not in the extract or the target (a worker loads whole)'
    from stg_{t} s join idmap m on m.tbl = 'employment' and m.staging_id = s.employment_id::uuid and not m.rejected
    where s.recorded_during_to is null and s.{q(col)} is not null and not {coded_ok(ref, 's.' + q(col))};""" + mark('employment'))
    checks.append("""
    insert into rejects (tbl, staging_key, workday_id, reason)
    select 'person', m.staging_id::text, m.external_id, 'every employment of this worker was rejected (a worker loads whole)'
    from idmap m where m.tbl = 'person' and not m.rejected
      and exists (select 1 from stg_employment e where e.person_id::uuid = m.staging_id)
      and not exists (select 1 from stg_employment e join idmap x on x.tbl = 'employment' and x.staging_id = e.id::uuid
                      where e.person_id::uuid = m.staging_id and not x.rejected);""" + mark('person'))
    s.append('do $$ declare n int; total int; begin loop total := 0;' + ''.join(checks) +
             '\n  exit when total = 0; end loop; end $$;')

    refused = lambda t, key, wid: (f"""
    exception when others then
      get stacked diagnostics st = returned_sqlstate, cn = constraint_name, msg = message_text;
      insert into rejects values ({lit(t)}, {key}, {wid}, pg_temp.refused(st, cn, msg), true);""")
    # 3. Coded reference tables.
    for c in CODED:
        t, key = c['table'], c['key']
        cols = [k for k in info[t] if k in targets[t]]
        sets = [k for k in cols if k != key]
        s.append(f"""
do $$ declare r record; res text; st text; cn text; msg text; begin
  for r in select * from stg_{t} g where not exists (select 1 from prereject p where p.tbl = {lit(t)} and p.staging_key = g.{q(key)})
           order by {q(key)} loop
    begin
      res := hr_load_put({lit(t)}, r.{q(key)}, jsonb_build_object({', '.join(f"{lit(k)}, {expr(k, info[t][k], targets[t][k])}" for k in sets)}));
      update stats set inserted = inserted + (res = 'inserted')::int, updated = updated + (res = 'updated')::int,
                       unchanged = unchanged + (res = 'unchanged')::int where tbl = {lit(t)};{refused(t, 'r.' + q(key), 'null')}
    end;
  end loop; end $$;""")

    def entity_pass(e, deferred_pass: bool):
        t = e['table']
        skip = e.get('skip', set())
        deferred = e.get('deferred', {})
        cols = [k for k in targets[t] if k in info[t] and k not in skip and k != 'id']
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
        # Through hr_load_put: updated in place only in the columns given and only when they differ, else inserted.
        # The first pass leaves self and forward references out (null on insert, untouched on update); the second
        # pass gives only those.
        given = [(k, v) for k, v in zip(cols, vals) if deferred_pass or k not in deferred]
        snap = "perform pg_temp.snapshot(r.iid);" if t == 'employment' else ''
        body = f"""
      res := hr_load_put({lit(t)}, r.iid::text, jsonb_build_object({', '.join(f'{lit(k)}, {v}' for k, v in given)}));
      if res <> 'unchanged' then insert into touched values ({lit(t)}, r.iid) on conflict do nothing; {snap} end if;"""
        s.append(f"""
do $$ declare r record; res text; st text; cn text; msg text; begin
  for r in select s.*, m.internal_id as iid, m.external_id as wid from stg_{t} s
           join idmap m on m.tbl = {lit(t)} and m.staging_id = s.id::uuid where not m.rejected order by s.id loop
    begin{body}{refused(t, 'r.id', 'r.wid')}
    end;
  end loop; end $$;""")

    by_name = {e['table']: e for e in ENTITIES}
    for t in ['company', 'org_unit', 'job_profile', 'position', 'person', 'employment']:
        entity_pass(by_name[t], False)
    for t in ['company', 'org_unit']:
        entity_pass(by_name[t], True)

    # 4. Versioned tables: the open versions of each group, replaced as a set when they differ. Every row here
    #    belongs to an employment that survived step 2, so its references resolve.
    for v in VERSIONED:
        t = v['table']
        cols = [k for k in targets[t] if k in info[t] and k not in VERSION_SKIP]
        vals = [remap(k, v['fks'][k], 's') if k in v['fks'] else expr(k, info[t].get(k), targets[t][k], 's') for k in cols]
        grp_target = ' and '.join(f"x.{q(g)} = v.{q(g)}" for g in v['group'])
        group = f"jsonb_build_object({', '.join(f'{lit(x)}, g.{q(x)}' for x in v['group'])})"
        # HR-015: a history load hangs each version on a migration.history event dated the day the version started
        # (hr_load_history writes them); a current-state load hangs the set on the employment's one snapshot event.
        write = (f"n := hr_load_history({lit(t)}, {group}, g.staged);" if history else
                 f"ev := pg_temp.snapshot(g.employment_id);\n        n := hr_load_replace({lit(t)}, {group}, g.staged, ev);")
        s.append(f"""
create temp table vv_{t} as
select s.id as staging_key, s.employment_id::uuid as staged_employment, {', '.join(f'{val} as {q(k)}' for k, val in zip(cols, vals))}
from stg_{t} s where s.recorded_during_to is null;
insert into stats (tbl, staged, rejected) select {lit(t)}, count(*), count(*) filter (where employment_id is null) from vv_{t};
do $$ declare g record; n int; ev bigint; st text; cn text; msg text; begin
  for g in select {', '.join(q(x) for x in v['group'])}, min(staged_employment::text) as staged_employment,
                  jsonb_agg(jsonb_build_object({', '.join(f"{lit(k)}, {q(k)}" for k in cols)}) order by lower(valid_during)) as staged,
                  count(*) as rows
           from vv_{t} where employment_id is not null group by {', '.join(q(x) for x in v['group'])} loop
    begin
      if g.staged = coalesce((select jsonb_agg(jsonb_build_object({', '.join(f"{lit(k)}, x.{q(k)}" for k in cols)}) order by lower(x.valid_during))
                              from tgt_{t} x, (select {', '.join(f'g.{q(x)} as {q(x)}' for x in v['group'])}) v
                              where {grp_target}), '[]') then
        update stats set unchanged = unchanged + g.rows where tbl = {lit(t)};
      else
        {write}
        update stats set inserted = inserted + (case when n = 0 then g.rows else 0 end),
                         updated = updated + (case when n > 0 then g.rows else 0 end) where tbl = {lit(t)};
      end if;{refused('employment', 'g.staged_employment', '(select external_id from idmap where tbl = ' + lit('employment') + ' and internal_id = g.employment_id)')}
    end;
  end loop; end $$;""")

    # 4b. HR-015, history only: the leave ledger of every loaded employment, for each plan the run names, brought to
    #     the staged lines date by date (hr_load_leave). An employment with no staged line is visited too, so a line
    #     the source no longer has is reversed. A plan the target lacks rejects those lines; nothing depends on them.
    if history:
        s.append("""
insert into stats (tbl, staged, rejected) select 'leave_ledger', count(*), count(*) filter (where not exists (
  select 1 from idmap m where m.tbl = 'employment' and m.staging_id = s.employment_id::uuid and not m.rejected)) from stg_leave_ledger s;
do $$ declare g record; n int; st text; cn text; msg text; begin
  for g in select m.internal_id as employment_id, m.staging_id::text as staged_employment, m.external_id as wid, p.plan_code,
                  (select count(*) from stg_leave_ledger s where s.employment_id::uuid = m.staging_id and s.plan_code = p.plan_code) as rows,
                  coalesce((select jsonb_agg(jsonb_build_object('entry_type', s.entry_type, 'days', s.days, 'effective_date', s.effective_date))
                            from stg_leave_ledger s where s.employment_id::uuid = m.staging_id and s.plan_code = p.plan_code), '[]') as lines
           from idmap m cross join (select distinct plan_code from stg_leave_ledger) p
           where m.tbl = 'employment' and not m.rejected order by 2, 4 loop
    begin
      n := hr_load_leave(g.employment_id, g.plan_code, g.lines);
      update stats set inserted = inserted + n, unchanged = unchanged + (case when n = 0 then g.rows else 0 end) where tbl = 'leave_ledger';
    exception when others then
      get stacked diagnostics st = returned_sqlstate, cn = constraint_name, msg = message_text;
      if g.rows > 0 then
        insert into rejects values ('leave_ledger', g.staged_employment || ' ' || g.plan_code, g.wid, pg_temp.refused(st, cn, msg), false);
        update stats set rejected = rejected + g.rows where tbl = 'leave_ledger';
      end if;
    end;
  end loop; end $$;""")
    s.append("select count(*) as history_events from event_log where event_type = 'migration.history' and load_batch_id = :batch \\gset")

    # 5. Stats, external_ref for every loaded entity row, then close the batch.
    for e in ENTITIES:
        t = e['table']
        s.append(f"""update stats set
  rejected = (select count(*) from idmap where tbl = {lit(t)} and rejected),
  inserted = (select count(*) from touched x join idmap m on m.tbl = x.tbl and m.internal_id = x.id where x.tbl = {lit(t)} and not m.existed and not m.rejected),
  updated = (select count(*) from touched x join idmap m on m.tbl = x.tbl and m.internal_id = x.id where x.tbl = {lit(t)} and m.existed and not m.rejected)
where tbl = {lit(t)};
update stats set unchanged = staged - inserted - updated - rejected where tbl = {lit(t)};""")
    for c in CODED:
        s.append(f"update stats set rejected = (select count(distinct staging_key) from rejects where tbl = {lit(c['table'])}) where tbl = {lit(c['table'])};")
    s.append(f"""
insert into stats (tbl, staged, inserted)
select 'external_ref', (select count(*) from stg_external_ref), count(*) filter (where hr_load_ref(m.tbl, m.external_id, m.internal_id))
from idmap m where not m.rejected and m.external_id is not null
  and not exists (select 1 from rejects j where j.tbl = m.tbl and j.staging_key = m.staging_id::text);
update stats set unchanged = (select count(*) from idmap where not rejected and external_id is not null) - inserted,
                 rejected = (select count(*) from idmap where rejected and external_id is not null) where tbl = 'external_ref';
select core_close_load_batch();""")
    # A refusal from the database means rows that depend on the refused one may have loaded: report the refusals
    # and roll back, so the caller can run again with them rejected up front.
    # One line per table and key: the first reason found is the one that explains it.
    s.append("delete from rejects r using rejects o where o.tbl = r.tbl and o.staging_key = r.staging_key and o.seq < r.seq;")
    s.append("select 'REFUSED ' || json_agg(json_build_object('tbl', tbl, 'key', staging_key, 'reason', reason)) as refused_json"
             " from rejects where refused \\gset")
    s.append("\\if :{?refused_json}\n\\echo :refused_json\nrollback;\n\\q\n\\endif")
    out_rejects = out / 'rejects.csv'
    s.append(f"\\copy (select tbl as table, staging_key, workday_id, reason from rejects order by 1, 2) to {lit(str(out_rejects))} with (format csv, header)")
    s.append(f"""select 'SUMMARY ' || json_build_object('run_id', current_setting('hr_load.run_id'), 'as_of', current_setting('hr_load.as_of'),
  'applied', {str(apply).lower()}, 'load_batch', :batch, 'snapshot_events', (select count(*) from snap),
  'history', {str(history).lower()}, 'history_events', :history_events,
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
    ap.add_argument('--run-by', required=True, help='the person running the load, by name or work email (on the load batch)')
    ap.add_argument('--history', action='store_true',
                    help='HR-015: load every version on a migration.history event dated the day it started, and the leave ledger')
    ap.add_argument('--run-by-person', help='their person id in the core, when they have one (on the load batch)')
    args, psql_args = ap.parse_known_args(argv)
    try:
        require_private_run(args.run)   # INT-023: a tenant run is read only from the private store
    except LocationError as e:
        sys.exit(f'staging: {e}')
    scope = HISTORY_SCOPE if args.history else IN_SCOPE
    manifest = read_manifest(args.run, scope)
    run_id = str(manifest.get('run_id', ''))
    if not RUN_ID.fullmatch(run_id):
        sys.exit(f'{args.run}: run_id must be letters, digits and . _ : - (at most 100)')
    try:
        as_of = dt.date.fromisoformat(str(manifest.get('as_of'))).isoformat()
    except ValueError:
        sys.exit(f'{args.run}: as_of must be a date (YYYY-MM-DD)')
    person = None
    if args.run_by_person:
        try:
            person = str(uuid.UUID(args.run_by_person))
        except ValueError:
            sys.exit('--run-by-person must be a person id (uuid)')
    args.out.mkdir(parents=True, exist_ok=True)
    origin = manifest['schemas']['core'].get('source', 'unknown')
    # Tenant data loads only through a login granted core_hr_loader (HR-028), never as the owner or the application.
    if not str(origin).startswith('synthetic:') and login_kind(psql_args) != 'hr_loader':
        sys.exit('refused: this run\'s source is not synthetic, and tenant data loads only as a login granted '
                 'core_hr_loader (HR-028), not as the owner or an application login.')
    source = f"staging run {run_id} ({origin})"
    prerejects: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        lines, info = stage(args.run, manifest, Path(tmp), scope)
        targets = {t: target_columns(t, psql_args) for t in scope}
        # A row the database refuses is rejected up front on the next attempt, so whatever depends on it is too.
        for _ in range(MAX_ATTEMPTS):
            sql = '\n'.join(['\\set ON_ERROR_STOP on', 'set client_min_messages = warning;', 'begin;', *lines,
                             build_sql(info, targets, as_of, run_id, args.run_by, person, source, args.apply, args.out, prerejects, args.history)])
            r = subprocess.run(['psql', '-X', '-q', '-A', '-t', *psql_args, '-f', '-'], input=sql, capture_output=True, text=True)
            if r.returncode:
                # Only the error lines, with quoted values masked: Actions logs are public.
                errors = [re.sub(r"'[^']*'|\"[^\"]*\"|\([^)]*\)=\([^)]*\)", '...', x) for x in r.stderr.splitlines() if 'ERROR' in x]
                sys.exit('load failed:\n' + '\n'.join(errors[:5]))
            refused = [x for x in r.stdout.splitlines() if x.startswith('REFUSED ')]
            if not refused:
                break
            # A foreign-key refusal is the consequence of another refusal in the same attempt; the reference checks
            # reject those rows next time with a clearer reason. Feed back the causes, or everything if that is all.
            items = json.loads(refused[0][8:])
            causes = [x for x in items if not x['reason'].startswith('refused by the database (23503')] or items
            known = {(x['tbl'], x['key']) for x in prerejects}
            prerejects += [x for x in causes if (x['tbl'], x['key']) not in known]
        else:
            sys.exit(f'load failed: the database still refused rows after {MAX_ATTEMPTS} attempts')
    summary = json.loads(next(x for x in r.stdout.splitlines() if x.startswith('SUMMARY '))[8:])
    summary['attempts'] = _ + 1
    (args.out / 'load_summary.json').write_text(json.dumps(summary, indent=1, sort_keys=True) + '\n')
    print(json.dumps(summary, sort_keys=True))
    return summary


if __name__ == '__main__':
    main()
