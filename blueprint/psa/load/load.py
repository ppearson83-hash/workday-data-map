"""PSA-016: load customers, contracts, contract lines, projects and approved time from a PSA staging run.

    python3 blueprint/psa/load/load.py --run <run dir> --out <dir> --run-by "<name>" [--apply] [psql args]

The run is what extract.py writes (or any source that writes the staging contract). Without --apply everything runs
and is counted, then rolled back. The loader:
  - validates the run (staging/validate.py: manifest, row counts, sha256, columns) and refuses one whose source is
    not synthetic: a tenant run waits for a PSA loader login with only the rights it needs (as HR-028 gave HR);
  - opens a load batch naming who ran it, under an advisory lock, in one transaction;
  - matches every row on its Workday id in external_ref (system workday; objects customer, customer_contract,
    customer_contract_line, project, time_block), so a second run updates in place and never duplicates; a new row
    takes the id the extract gave it and gets its external_ref row;
  - turns every reference into the target's id through external_ref: the run's own rows, or company, worker (a
    person; a time block's worker is that person's primary employment), employment, project_task, project_role
    already in the target. A reference it cannot find rejects the row, and rows that need a rejected row fall out
    the same way, in load order: customer party, customer account, contract, project, contract line, time (a
    contract or project needs its customer's account, so a rejected account rejects them); a Workday id whose
    target row was removed is rejected, never reported unchanged;
  - writes only the columns the source map fills, keeps keys the application added to attributes, and lists every
    insert, update and new Workday id in load_batch_row. Approved time loads as source 'import' and is billed by the
    usual trigger; approved time Workday later changes is rejected, as the database refuses it (a correction is a
    new entry);
  - writes <out>/rejects.csv (table, staging key, Workday id, reason; values in database messages are masked) and
    <out>/load_report.json (counts per table and outcome). Nothing is dropped silently.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from staging.validate import validate  # noqa: E402

SOURCE_MAP = ROOT / 'blueprint/psa/source_map/source_map.csv'

# table -> (qualified name, key column, own Workday object, {reference column: object}, rule columns, insert-only)
TABLES = {
    'party': ('party', 'id', 'customer', {}, ['party_number', 'name', 'status'], ['id', 'roles']),
    'customer_account': ('psa.customer_account', 'party_id', None, {'party_id': 'customer'}, ['attributes'], []),
    'customer_contract': ('psa.customer_contract', 'id', 'customer_contract',
                          {'company_id': 'company', 'customer_id': 'customer_account', 'bill_to_customer_id': 'customer_account'},
                          ['status', 'attributes'], ['id']),
    'project': ('psa.project', 'id', 'project',
                {'company_id': 'company', 'customer_id': 'customer_account', 'manager_person_id': 'worker'}, ['attributes'], ['id']),
    'contract_line': ('psa.contract_line', 'id', 'customer_contract_line',
                      {'contract_id': 'customer_contract', 'project_id': 'project'}, ['attributes'], ['id']),
    'time_entry': ('psa.time_entry', 'id', 'time_block',
                   {'employment_id': 'employment', 'project_id': 'project', 'task_id': 'project_task',
                    'project_role_id': 'project_role'}, ['source', 'attributes'], ['id']),
}
ORDER = ['party', 'customer_account', 'customer_contract', 'project', 'contract_line', 'time_entry']
AREA = {'party': 'core'}


def mapped_columns(table: str) -> list[str]:
    """The columns a load writes: the ones the source map fills from Workday, plus the rule columns."""
    qual, key, own, refs, rules, _ = TABLES[table]
    cols = []
    if table != 'party':
        with open(SOURCE_MAP, newline='') as f:
            cols = [r['column'] for r in csv.DictReader(f)
                    if r['table'] == table and r['source_type'] in ('wws', 'raas') and r['column'] != key]
    return cols + [c for c in rules if c not in cols]


LOAD_SQL = r"""
create temp table load_map (object text, wid text, internal uuid, primary key (object, wid)) on commit drop;
create temp table load_result (tbl text, row_key text, workday_id text, outcome text, reason text) on commit drop;

-- the target id of a Workday id: this run's rows first, then external_ref; a time block's worker is a person, whose
-- primary employment the time is booked to
create function pg_temp.wd(p_object text, p_wid text) returns uuid language sql stable as $f$
  select case when p_object = 'customer_account' then
    -- a contract or project needs its customer's party and PSA account: a rejected account rejects them too
    (select a.party_id from psa.customer_account a where a.party_id = pg_temp.wd('customer', p_wid))
  else coalesce(
    (select internal from pg_temp.load_map where object = p_object and wid = p_wid),
    (select internal_id from external_ref where system = 'workday' and object = p_object and external_id = p_wid),
    case when p_object = 'employment' then
      (select e.id from external_ref x join employment e on e.person_id = x.internal_id
        where x.system = 'workday' and x.object = 'worker' and x.external_id = p_wid
        order by e.is_primary desc, e.hire_date desc limit 1) end) end
$f$;

do $do$
declare
  cfg jsonb := current_setting('psa_load.config')::jsonb;
  t text; c jsonb; s record; r jsonb; wid text; ref_col text; ref_obj text; v uuid; existing uuid; n int;
  cols text[]; ins_cols text[]; jcols text[]; reason text; key text; qual text;
begin
  for t in select jsonb_array_elements_text(cfg -> 'order') loop
    c := cfg -> 'tables' -> t;
    qual := c ->> 'qual'; key := c ->> 'key';
    cols := array(select jsonb_array_elements_text(c -> 'cols'));
    ins_cols := cols || array(select jsonb_array_elements_text(c -> 'insert_only'));
    jcols := array(select jsonb_array_elements_text(c -> 'json_cols'));
    for s in execute format('select * from pg_temp.%I', 'stg_' || t) loop
      r := to_jsonb(s);
      wid := coalesce(r -> 'attributes' ->> 'workday_id', replace(r ->> key, '-', ''));
      begin
        -- json, jsonb and array columns are staged as JSON text
        foreach ref_col in array jcols loop
          if r ->> ref_col is not null then r := jsonb_set(r, array[ref_col], (r ->> ref_col)::jsonb); end if;
        end loop;
        if r ? 'attributes' and jsonb_typeof(r -> 'attributes') = 'object' then
          wid := coalesce(r -> 'attributes' ->> 'workday_id', wid);
        end if;
        reason := null;
        for ref_col, ref_obj in select * from jsonb_each_text(c -> 'refs') loop
          continue when r ->> ref_col is null;
          v := pg_temp.wd(ref_obj, replace(r ->> ref_col, '-', ''));
          if v is null then
            reason := format('%s: Workday %s %s is not in this run or the target', ref_col, ref_obj, replace(r ->> ref_col, '-', ''));
            exit;
          end if;
          r := jsonb_set(r, array[ref_col], to_jsonb(v));
        end loop;
        if reason is not null then
          insert into pg_temp.load_result values (t, to_jsonb(s) ->> key, wid, 'rejected', reason);
          continue;
        end if;
        existing := case when c ->> 'own' is null then null else pg_temp.wd(c ->> 'own', wid) end;
        if c ->> 'own' is null then   -- customer_account: keyed by its party
          execute format('select %I from %s where %I = $1', key, qual, key) into existing using (r ->> key)::uuid;
        end if;
        if existing is not null and c ->> 'own' is not null then
          execute format('select %I from %s where %I = $1', key, qual, key) into v using existing;
          if v is null then   -- the Workday id points at a row someone removed: say so, never report it unchanged
            insert into pg_temp.load_result values (t, existing::text, wid, 'rejected',
              'external_ref names a ' || t || ' row that is no longer there; restore the row or remove its Workday id');
            continue;
          end if;
        end if;
        if existing is null then
          execute format('insert into %s (%s) select %s from jsonb_populate_record(null::%s, $1)',
                         qual, (select string_agg(distinct quote_ident(x), ', ') from unnest(ins_cols || array[key]) x),
                         (select string_agg(distinct quote_ident(x), ', ') from unnest(ins_cols || array[key]) x), qual)
            using jsonb_strip_nulls(r);
          existing := (r ->> key)::uuid;
          insert into pg_temp.load_result values (t, r ->> key, wid, 'inserted', null);
          insert into load_batch_row (load_batch_id, table_name, row_key, op)
            values (core_current_load_batch(), qual, existing::text, 'insert');
          if c ->> 'own' is not null then
            insert into external_ref (system, object, external_id, internal_id) values ('workday', c ->> 'own', wid, existing);
            insert into load_batch_row (load_batch_id, table_name, row_key, op)
              values (core_current_load_batch(), qual, existing::text, 'ref');
          end if;
        else
          r := jsonb_set(r, array[key], to_jsonb(existing));
          execute format('update %1$s t set %2$s from jsonb_populate_record(null::%1$s, $1) n where t.%3$I = $2 and (%4$s)',
                         qual,
                         (select string_agg(case when x = 'attributes' then 'attributes = t.attributes || coalesce(n.attributes, ''{}'')'
                                                 else format('%1$I = n.%1$I', x) end, ', ') from unnest(cols) x),
                         key,
                         (select string_agg(case when x = 'attributes' then 'not t.attributes @> coalesce(n.attributes, ''{}'')'
                                                 else format('t.%1$I is distinct from n.%1$I', x) end, ' or ') from unnest(cols) x))
            using r, existing;
          get diagnostics n = row_count;
          insert into pg_temp.load_result values (t, existing::text, wid, case when n > 0 then 'updated' else 'unchanged' end, null);
          if n > 0 then
            insert into load_batch_row (load_batch_id, table_name, row_key, op)
              values (core_current_load_batch(), qual, existing::text, 'update');
          end if;
        end if;
        if c ->> 'own' is not null then
          insert into pg_temp.load_map values (c ->> 'own', wid, existing) on conflict do nothing;
        end if;
      exception when others then
        -- the database refused the row: keep the SQLSTATE and the message with quoted values masked
        insert into pg_temp.load_result values (t, to_jsonb(s) ->> key, wid, 'rejected',
          sqlstate || ': ' || regexp_replace(regexp_replace(sqlerrm, '"[^"]*"|''[^'']*''', '"…"', 'g'), '\([^()]*\)=\([^()]*\)', '(…)=(…)', 'g'));
      end;
    end loop;
  end loop;
end $do$;
"""


def text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if hasattr(v, 'isoformat'):
        return v.isoformat()
    s = str(v)
    return s if s != '' else None


def build_script(run: Path, manifest: dict, work: Path, apply: bool, run_by: str) -> tuple[str, dict]:
    import pyarrow.parquet as pq
    lines = [r'\set ON_ERROR_STOP 1', r'\pset tuples_only on', r'\pset format unaligned', 'begin;',
             'set local search_path = psa, public, pg_temp;',
             "select pg_advisory_xact_lock(hashtext('psa-load'));",
             r"select core_open_load_batch(:'run_by', :'source') as batch \gset"]
    cfg = {'order': [], 'tables': {}}
    for t in ORDER:
        area = AREA.get(t, 'psa')
        entry = manifest['schemas'].get(area, {}).get('tables', {}).get(t)
        if entry is None:
            continue
        tbl = pq.read_table(run / entry['file'])
        names = tbl.column_names
        path = work / f'{t}.csv'
        with path.open('w', newline='') as f:
            w = csv.writer(f)
            for row in tbl.to_pylist():
                w.writerow(['' if (x := text(row[n])) is None else x for n in names])
        # the record's own key first, so a rejected row is named by it
        qual, key, own, refs, rules, ins = TABLES[t]
        cols = [key] + [n for n in names if n != key]
        lines.append(f'create temp table "stg_{t}" (' + ', '.join(f'"{n}" text' for n in cols) + ') on commit drop;')
        lines.append(f'\\copy "stg_{t}" (' + ', '.join(f'"{n}"' for n in names) + f") from '{path}' with (format csv)")
        jcols = [c['name'] for c in entry['columns'] if c['pg_type'] in ('jsonb', 'json') or c['pg_type'].startswith('_')]
        cfg['order'].append(t)
        cfg['tables'][t] = {'qual': qual, 'key': key, 'own': own, 'refs': refs, 'cols': mapped_columns(t),
                            'insert_only': ins, 'json_cols': jcols}
    lines.append(r"select set_config('psa_load.config', :'config', true) is not null as configured \gset")
    lines.append(LOAD_SQL)
    lines.append("select 'psa-load-result ' || jsonb_build_object('batch', :batch, 'rows', coalesce(jsonb_agg(to_jsonb(r) order by r.tbl, r.row_key), '[]'))::text "
                 "from pg_temp.load_result r;")
    lines.append('select core_close_load_batch() is not null as closed \\gset')
    lines.append('commit;' if apply else 'rollback;')
    return '\n'.join(lines) + '\n', cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--run-by', required=True, help='who runs the load (recorded on the load batch)')
    ap.add_argument('--apply', action='store_true', help='commit; without it the load runs and is rolled back')
    a, psql_args = ap.parse_known_args(argv)
    manifest = validate(a.run)
    sources = {s['source'] for s in manifest['schemas'].values()}
    if not all(s.startswith('synthetic:') for s in sources):
        sys.exit('refused: this run is not synthetic. Tenant runs load once a PSA loader login with only the rights it '
                 'needs exists (the HR-028 pattern); until then only synthetic runs load.')
    if not re.fullmatch(r'[^\x00-\x1f]{1,200}', a.run_by):
        sys.exit('--run-by: 1 to 200 printable characters')
    a.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        script, cfg = build_script(a.run, manifest, Path(tmp), a.apply, a.run_by)
        res = subprocess.run(['psql', '-X', '-q', *psql_args, '-v', f'run_by={a.run_by}',
                              '-v', f"source=psa-load {manifest['run_id']} {','.join(sorted(sources))}",
                              '-v', f'config={json.dumps(cfg)}'], input=script, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(res.stderr)
        return 2
    result = json.loads(next(x for x in res.stdout.splitlines() if x.startswith('psa-load-result '))[16:])
    rows = result['rows']
    with (a.out / 'rejects.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['table', 'staging_key', 'workday_id', 'reason'])
        for r in rows:
            if r['outcome'] == 'rejected':
                w.writerow([r['tbl'], r['row_key'], r['workday_id'], r['reason']])
    counts: dict = {}
    for r in rows:
        counts.setdefault(r['tbl'], {}).setdefault(r['outcome'], 0)
        counts[r['tbl']][r['outcome']] += 1
    report = {'run_id': manifest['run_id'], 'as_of': manifest['as_of'], 'applied': a.apply, 'load_batch': result['batch'],
              'tables': counts, 'rejected': sum(1 for r in rows if r['outcome'] == 'rejected')}
    (a.out / 'load_report.json').write_text(json.dumps(report, indent=1, sort_keys=True) + '\n')
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
