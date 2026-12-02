"""Publish the assessment check catalogue for the explorer (MAP-018).

    python3 pipeline/checks.py data

Reads kb/library/assessment/checks.csv (the keyed check catalogue, KB contract 1.1)
and writes data/assessment_checks.parquet: one row per check with its catalog
tables, columns and API operations as lists, its other read sources, and map_support
computed by kb/libraries.py next to the hand-written label. In the explorer's SQL tab
a check joins to its tables' security domains:

    select c.check_id, t.table_name, d.domain
    from chk c cross join unnest(c.tables) as t(table_name)
    join dom d on d.table_name = t.table_name
    where c.check_id = 'ORG-01' group by all order by 2, 3

The catalogue holds check designs only (no tenant values); source is 'inferred'."""
import csv
import os
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
from kb import libraries  # noqa: E402
from kb.keys import Resolver  # noqa: E402

CHECKS = os.path.join(ROOT, 'kb', 'library', 'assessment', 'checks.csv')


def main(data):
    with open(CHECKS, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    support = {c['check_id']: c for c in libraries.check_support(rows, Resolver(data), libraries._n_columns(data))}
    v = libraries._vals
    out = [dict(check_id=r['check_id'], pack=r['pack'], check=r['check'], insight=r['insight'],
                tables=v(r['tables']), column_refs=v(r['column_refs']), op_ids=v(r['op_ids']),
                data_sources=v(r['data_sources']), candidate_ops=v(r['candidate_ops']), derived_from=v(r['derived_from']),
                not_in_catalog=r['not_in_catalog'] or None,
                map_support=support[r['check_id']]['computed'], map_support_stated=r['map_support_stated'],
                source=r['source'])
           for r in rows]
    pd.DataFrame(out).to_parquet(f'{data}/assessment_checks.parquet', index=False)
    print('assessment checks:', len(out), {k: sum(o['map_support'] == k for o in out) for k in libraries.ORDER})


if __name__ == '__main__':
    main(sys.argv[1])
