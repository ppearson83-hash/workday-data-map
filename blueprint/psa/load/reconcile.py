"""PSA-016: reconcile a PSA load against what Workday says, per project.

    python3 blueprint/psa/load/reconcile.py --controls <controls.csv> --out <dir> [--explained explained.csv] [psql args]

controls.csv is Workday's side for the same as-of date, from a Workday report (no header): metric,key,value, keyed by
the project's Workday id (WID), with these metrics:
  open_contract_value   active contract lines on contracts that are not closed or cancelled, by billable project
  unbilled_hours        approved billable hours not yet invoiced (PSA: billable rows unbilled or on hold)
  unbilled_amount       their priced amount
  open_invoice_amount   invoice lines on approved, sent or part-paid invoices
The target's side is read from the PSA tables for every project that has a Workday id in external_ref. Every
metric and project is listed in <out>/reconciliation.csv with source, target and difference, and every non-zero
difference is listed again on the console. explained.csv (metric,key,reason; one line per key, no wildcards) records
differences someone has investigated. The run exits 1 while any difference is unexplained. The report holds totals,
Workday ids and project codes, never names.
"""
from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

METRICS = ('open_contract_value', 'unbilled_hours', 'unbilled_amount', 'open_invoice_amount')

TARGET_SQL = """
set search_path = psa, public;
copy (
  with p as (select x.external_id as wid, pr.id, pr.code from external_ref x join psa.project pr on pr.id = x.internal_id
             where x.system = 'workday' and x.object = 'project')
  select 'open_contract_value', p.wid, p.code, coalesce(sum(cl.amount), 0)
    from p left join psa.contract_line cl on cl.project_id = p.id and cl.status = 'active'
           and exists (select 1 from psa.customer_contract c where c.id = cl.contract_id and c.status not in ('closed', 'cancelled'))
   group by p.wid, p.code
  union all
  select 'unbilled_hours', p.wid, p.code, coalesce(sum(b.quantity), 0)
    from p left join psa.billable_transaction b on b.project_id = p.id and b.status in ('unbilled', 'on_hold') group by p.wid, p.code
  union all
  select 'unbilled_amount', p.wid, p.code, coalesce(sum(b.amount), 0)
    from p left join psa.billable_transaction b on b.project_id = p.id and b.status in ('unbilled', 'on_hold') group by p.wid, p.code
  union all
  select 'open_invoice_amount', p.wid, p.code, coalesce(sum(il.amount), 0)
    from p left join psa.invoice_line il on il.project_id = p.id
           and exists (select 1 from psa.invoice i where i.id = il.invoice_id and i.status in ('approved', 'sent', 'partially_paid'))
   group by p.wid, p.code
) to stdout with (format csv);
"""


def read_controls(path: Path) -> dict:
    out = {}
    with path.open(newline='') as f:
        for i, row in enumerate(csv.reader(f), 1):
            if not row or row[0].startswith('#'):
                continue
            if len(row) != 3 or row[0] not in METRICS:
                sys.exit(f'{path.name} line {i}: expected metric,key,value with metric one of {", ".join(METRICS)}')
            if (row[0], row[1]) in out:
                sys.exit(f'{path.name} line {i}: {row[0]} {row[1]} is listed twice')
            out[(row[0], row[1])] = Decimal(row[2])
    return out


def read_explained(path: Path | None) -> dict:
    if not path:
        return {}
    out = {}
    with path.open(newline='') as f:
        for r in csv.DictReader(f):
            if '*' in r['key']:
                sys.exit(f'{path.name}: no wildcards ({r["metric"]} {r["key"]})')
            out[(r['metric'], r['key'])] = r['reason']
    return out


def target(psql_args: list[str]) -> tuple[dict, dict]:
    res = subprocess.run(['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', *psql_args], input=TARGET_SQL,
                         capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit(res.stderr)
    vals, codes = {}, {}
    for metric, wid, code, v in csv.reader(io.StringIO(res.stdout)):
        vals[(metric, wid)] = Decimal(v)
        codes[wid] = code
    return vals, codes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--controls', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--explained', type=Path)
    a, psql_args = ap.parse_known_args(argv)
    src, why = read_controls(a.controls), read_explained(a.explained)
    tgt, codes = target(psql_args)
    a.out.mkdir(parents=True, exist_ok=True)
    unexplained = 0
    with (a.out / 'reconciliation.csv').open('w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['metric', 'project_workday_id', 'project_code', 'source', 'target', 'difference', 'explained'])
        for metric, key in sorted(set(src) | set(tgt), key=lambda k: (METRICS.index(k[0]), k[1])):
            s, t = src.get((metric, key), Decimal(0)), tgt.get((metric, key), Decimal(0))
            d = t - s
            reason = why.get((metric, key), '')
            w.writerow([metric, key, codes.get(key, ''), s, t, d, reason])
            if d != 0:
                print(f'{metric} {key} {codes.get(key, "(not loaded)")}: source {s} target {t} difference {d}'
                      + (f' (explained: {reason})' if reason else ' UNEXPLAINED'))
                unexplained += 0 if reason else 1
    print(f'{unexplained} unexplained difference(s); report {a.out / "reconciliation.csv"}')
    return 1 if unexplained else 0


if __name__ == '__main__':
    sys.exit(main())
