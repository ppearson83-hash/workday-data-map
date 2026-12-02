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

It also writes data/setup_objects.parquet (ASM-006): the setup layer, one row per
configuration object the checks need beyond the catalog, with its read path,
evidence (evidenced, documented, none), limits and source tag. Each check carries
setup_needed and map_support_with_setup, the computed value once that layer is read.

The catalogue holds check designs only (no tenant values); source is 'inferred'."""
import csv
import os
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
from kb import libraries  # noqa: E402
from kb.keys import Resolver  # noqa: E402

LIB = os.path.join(ROOT, 'kb', 'library', 'assessment')
CHECKS = os.path.join(LIB, 'checks.csv')
SETUP = os.path.join(LIB, 'setup_objects.csv')


def main(data):
    with open(CHECKS, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    v = libraries._vals
    with open(SETUP, newline='', encoding='utf-8') as f:
        setup_rows = list(csv.DictReader(f))
    resolver, n_columns = Resolver(data), libraries._n_columns(data)
    checks = libraries.check_support(rows, resolver, n_columns)
    setup = libraries.setup_objects(setup_rows, resolver, n_columns)
    libraries.with_setup(checks, {r['check_id']: v(r['setup_needed']) for r in rows}, setup)
    support = {c['check_id']: c for c in checks}
    used = {}
    for r in rows:
        for s_id in v(r['setup_needed']):
            used.setdefault(s_id, []).append(r['check_id'])
    so = [dict(setup_id=r['setup_id'], name=r['name'], area=r['area'], what_it_holds=r['what_it_holds'],
               tables=v(r['tables']), op_ids=v(r['op_ids']), candidate_ops=v(r['candidate_ops']),
               data_sources=v(r['data_sources']), read_path=r['read_path'], evidence=r['evidence'],
               evidence_areas=v(r['evidence_areas']), evidence_note=r['evidence_note'] or None, limits=r['limits'] or None,
               stub_tables=setup[r['setup_id']]['stub_tables'], used_by=used.get(r['setup_id'], []), source=r['source'])
          for r in setup_rows]
    pd.DataFrame(so).to_parquet(f'{data}/setup_objects.parquet', index=False)
    out = [dict(check_id=r['check_id'], pack=r['pack'], check=r['check'], insight=r['insight'],
                tables=v(r['tables']), column_refs=v(r['column_refs']), op_ids=v(r['op_ids']),
                data_sources=v(r['data_sources']), candidate_ops=v(r['candidate_ops']), derived_from=v(r['derived_from']),
                not_in_catalog=r['not_in_catalog'] or None,
                map_support=support[r['check_id']]['computed'], map_support_stated=r['map_support_stated'],
                setup_needed=v(r['setup_needed']),
                map_support_with_setup=support[r['check_id']]['with_setup'],
                setup_basis=support[r['check_id']]['setup_basis'] or None,
                setup_gaps=support[r['check_id']]['setup_gaps'],
                history_needed=r.get('history_needed') or None,
                source=r['source'])
           for r in rows]
    pd.DataFrame(out).to_parquet(f'{data}/assessment_checks.parquet', index=False)
    print('assessment checks:', len(out), {k: sum(o['map_support'] == k for o in out) for k in libraries.ORDER},
          'with setup:', {k: sum(o['map_support_with_setup'] == k for o in out) for k in libraries.ORDER},
          'setup objects:', len(so))


if __name__ == '__main__':
    main(sys.argv[1])
