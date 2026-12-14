"""HR-008: reconcile a load against the Workday totals.

    python3 blueprint/hr/load/reconcile.py --run <staging run> --controls <controls.csv> --out <report dir>
        [--explained <explained.csv>] [--load <load_summary.json>] [--domains core_hr,absence,compensation] [--record]
        [psql args for the target core...]

controls.csv is what Workday says, from a Workday report run for the same as-of date (no header):
    metric,key,value
    headcount_by_supervisory_org,<supervisory org Workday id>,<count>
    fte_by_supervisory_org,<supervisory org Workday id>,<sum of FTE>
    base_pay_by_grade,<grade> <currency>,<sum of annual base pay>
    time_off_balance,<employment Workday id> <leave plan>,<balance in days>      (domain absence, HR-015)
The target side comes from the governed views (rpt_headcount_on, HR-007) on the run's as-of date, with each
supervisory org named by its Workday id through external_ref. Every line shows source, target and the difference.

explained.csv (optional, header metric,key,reason) records differences someone has investigated, one line per key: a
wildcard is refused, so an explanation can never hide a whole metric. The report also counts the loader's rejects (from --load or <out>/load_summary.json).

HR-015: each metric belongs to a cutover domain (core_hr: headcount and FTE; compensation: base pay; absence:
time-off balances, from the leave ledger lines dated up to the as-of date, one line per employment and plan, so a
difference names the person by Workday id). --domains picks which are reconciled (default core_hr,compensation, as
HR-008 did). --record stores the result of each of those domains in the core (cutover_record, migration 0073): the
metric and key of every line that differs, no figures, with the sha256 of reconciliation.json. The cutover gate
(cutover_gate()) then stays closed for a domain until a named HR admin signs each difference off there
(cutover_sign_off), so --record takes no --explained file. The domains are recorded in one transaction, all or none,
with the highest load batch that had written rows when the target totals were read (cutover_load_mark(), read in the
same statement as the totals): the gate is closed for a domain while a later load has written rows, however the load
and the reconciliation overlapped. cutover_record refuses while an HR load is running or a load batch is open.

Writes <out>/reconciliation.json and <out>/reconciliation.md: counts, totals and Workday ids only, no names. Exits 1
when any difference is not explained, 0 when every line matches or is explained.
"""
from __future__ import annotations

import argparse
import csv
import decimal
import hashlib
import json
import subprocess
import sys
from pathlib import Path

METRICS = {
    'headcount_by_supervisory_org': 'Headcount by supervisory organization',
    'fte_by_supervisory_org': 'FTE by supervisory organization',
    'base_pay_by_grade': 'Annual base pay by grade',
    'time_off_balance': 'Time-off balance by employment and plan',
}
DOMAINS = {'core_hr': ['headcount_by_supervisory_org', 'fte_by_supervisory_org'], 'compensation': ['base_pay_by_grade'],
           'absence': ['time_off_balance']}
DOMAIN_OF = {m: d for d, ms in DOMAINS.items() for m in ms}

TARGET_SQL = """
with h as (select * from rpt_headcount_on(%(as_of)s::date, now()))
select json_build_object('seen_load_batch', %(mark)s, 'lines', json_agg(json_build_array(metric, key, value))) from (
select 'headcount_by_supervisory_org' as metric, coalesce(r.external_id, '(none)') as key, count(*)::text as value
from h left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = h.supervisory_org_id
group by 2
union all
select 'fte_by_supervisory_org', coalesce(r.external_id, '(none)'), round(sum(h.fte), 2)::text
from h left join external_ref r on r.system = 'workday' and r.object = 'organization' and r.internal_id = h.supervisory_org_id
group by 2
union all
select 'base_pay_by_grade', coalesce(h.pay_grade, '(none)') || ' ' || coalesce(h.pay_currency, '---'), round(sum(h.annual_base_pay), 2)::text
from h where h.annual_base_pay is not null group by 2
union all
select 'time_off_balance', r.external_id || ' ' || l.plan_code, sum(l.days)::text
from leave_ledger l join external_ref r on r.system = 'workday' and r.object = 'employment' and r.internal_id = l.employment_id
where l.effective_date <= %(as_of)s::date group by 2) x
"""


def target_totals(as_of: str, psql_args: list[str], mark: bool = False) -> tuple[dict, int | None]:
    """The target's totals and, with mark (HR-015, --record), the highest load batch that had written rows: one
    statement, so one snapshot, and the batch names exactly the loads the totals include."""
    sql = TARGET_SQL % {'as_of': "'" + as_of.replace("'", "''") + "'",
                        'mark': '(select cutover_load_mark())' if mark else 'null::bigint'}
    out = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c', sql],
                         check=True, capture_output=True, text=True).stdout.strip()
    got = json.loads(out)
    return {(m, k): decimal.Decimal(v) for m, k, v in (got['lines'] or [])}, got['seen_load_batch']


def read_controls(path: Path) -> dict:
    rows = {}
    with open(path, newline='') as f:
        for n, row in enumerate(csv.reader(f), 1):
            if not row or row[0] == 'metric':
                continue
            if len(row) != 3 or row[0] not in METRICS:
                sys.exit(f'{path}:{n}: expected metric,key,value with a metric from {", ".join(METRICS)}')
            rows[(row[0], row[1])] = decimal.Decimal(row[2])
    return rows


def read_explained(path: Path | None) -> dict:
    if not path:
        return {}
    out = {}
    with open(path, newline='') as f:
        for n, r in enumerate(csv.DictReader(f), 2):
            if r.get('metric') not in METRICS or not r.get('key') or r['key'] == '*' or not (r.get('reason') or '').strip():
                sys.exit(f'{path}:{n}: expected metric,key,reason with a known metric, one key (no *) and a reason')
            out[(r['metric'], r['key'])] = r['reason']
    return out


def reconcile(source: dict, target: dict, explained: dict) -> list[dict]:
    lines = []
    for metric, key in sorted(set(source) | set(target)):
        s, t = source.get((metric, key), decimal.Decimal(0)), target.get((metric, key), decimal.Decimal(0))
        diff = t - s
        reason = explained.get((metric, key))
        status = 'match' if diff == 0 else ('explained' if reason else 'unexplained')
        lines.append({'metric': metric, 'key': key, 'source': str(s), 'target': str(t), 'difference': str(diff),
                      'status': status, 'reason': reason if diff != 0 else None})
    return lines


def record(report: dict, sha: str, domains: list[str], seen_load_batch: int | None, psql_args: list[str]) -> dict:
    """Store each domain's result in the core (cutover_record), all in one transaction: every domain is recorded or
    none is. Values go in as psql variables, never pasted."""
    sql, variables = ['begin;'], ['-v', f"run_id={report['run_id']}", '-v', f"as_of={report['as_of']}", '-v', f'sha={sha}',
                                  '-v', f"seen={'' if seen_load_batch is None else int(seen_load_batch)}"]
    for i, d in enumerate(domains):
        lines = [x for x in report['lines'] if DOMAIN_OF[x['metric']] == d]
        diffs = [{'metric': x['metric'], 'key': x['key']} for x in lines if x['status'] != 'match']
        variables += ['-v', f'domain{i}={d}', '-v', f'lines{i}={len(lines)}', '-v', f'diffs{i}={json.dumps(diffs)}']
        sql.append(f"select cutover_record(:'domain{i}', :'run_id', :'as_of'::date, :'lines{i}'::int, :'diffs{i}'::jsonb, :'sha', "
                   "nullif(:'seen', '')::bigint);")
    sql.append('commit;')
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *variables, *psql_args, '-f', '-'],
                       input='\n'.join(sql) + '\n', capture_output=True, text=True)
    if r.returncode:
        sys.exit('cutover_record failed, nothing recorded: ' + ' '.join(x for x in r.stderr.splitlines() if 'ERROR' in x)[:300])
    return dict(zip(domains, (int(x) for x in r.stdout.split())))


def markdown(report: dict) -> str:
    out = [f"# Reconciliation: run {report['run_id']}, as of {report['as_of']}", '',
           f"Source: Workday totals ({report['controls']}). Target: the core's governed views (rpt_headcount_on).", '',
           f"Result: **{report['result']}**. Lines: {report['counts']['match']} match, "
           f"{report['counts']['explained']} explained, {report['counts']['unexplained']} unexplained. "
           f"Rows the loader rejected: {report['load_rejects'] if report['load_rejects'] is not None else 'not given'}.", '']
    for metric, title in METRICS.items():
        if DOMAIN_OF[metric] not in report['domains']:
            continue
        rows = [x for x in report['lines'] if x['metric'] == metric]
        out += [f'## {title}', '', '| Key | Workday | Core | Difference | Status |', '|---|---:|---:|---:|---|']
        for x in rows:
            status = x['status'] + (f": {x['reason']}" if x['reason'] else '')
            out.append(f"| {x['key']} | {x['source']} | {x['target']} | {x['difference']} | {status} |")
        source_total = sum(decimal.Decimal(x['source']) for x in rows)
        target_total = sum(decimal.Decimal(x['target']) for x in rows)
        out += [f'| **Total** | {source_total} | {target_total} | {target_total - source_total} | |', '']
    return '\n'.join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--controls', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--explained', type=Path)
    ap.add_argument('--load', type=Path, help='the loader\'s load_summary.json (default <out>/load_summary.json)')
    ap.add_argument('--domains', default='core_hr,compensation',
                    help='the cutover domains to reconcile: core_hr, compensation, absence (default core_hr,compensation)')
    ap.add_argument('--record', action='store_true', help='HR-015: store each domain\'s result in the core for the cutover gate')
    args, psql_args = ap.parse_known_args(argv)
    domains = [d for d in args.domains.split(',') if d]
    if not domains or any(d not in DOMAINS for d in domains):
        sys.exit(f'--domains takes {", ".join(DOMAINS)}')
    if args.record and args.explained:
        sys.exit('--record takes no --explained: a recorded difference is signed off in the core (cutover_sign_off)')
    manifest = json.loads((args.run / 'manifest.json').read_text())
    as_of = manifest['as_of']
    scope = lambda rows: {k: v for k, v in rows.items() if DOMAIN_OF[k[0]] in domains}
    target, seen_load_batch = target_totals(as_of, psql_args, mark=args.record)
    lines = reconcile(scope(read_controls(args.controls)), scope(target), read_explained(args.explained))
    counts = {k: sum(1 for x in lines if x['status'] == k) for k in ('match', 'explained', 'unexplained')}
    load = args.load or args.out / 'load_summary.json'
    rejects = json.loads(load.read_text())['rejected'] if load.exists() else None
    report = {'run_id': manifest['run_id'], 'as_of': as_of, 'controls': args.controls.name, 'counts': counts,
              'domains': domains,
              'load_rejects': rejects, 'result': 'reconciled' if counts['unexplained'] == 0 else 'differences to explain',
              'lines': lines}
    if args.record:
        report['seen_load_batch'] = seen_load_batch
    args.out.mkdir(parents=True, exist_ok=True)
    body = json.dumps(report, indent=1) + '\n'
    (args.out / 'reconciliation.json').write_text(body)
    if args.record:
        ids = record(report, hashlib.sha256(body.encode()).hexdigest(), domains, seen_load_batch, psql_args)
        print('recorded for the cutover gate: ' + ', '.join(f'{d} (reconciliation {i})' for d, i in ids.items()))
    (args.out / 'reconciliation.md').write_text(markdown(report) + '\n')
    print(f"{report['result']}: {counts['match']} match, {counts['explained']} explained, "
          f"{counts['unexplained']} unexplained; {rejects} rows rejected by the load")
    return 1 if counts['unexplained'] else 0


if __name__ == '__main__':
    sys.exit(main())
