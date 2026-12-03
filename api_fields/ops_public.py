"""MAP-034: the public load and export operations to capture field lists for, api_fields/ops_public.csv.

    python3 api_fields/ops_public.py <field_gaps_public_ops.csv>

The input is the implementation catalogue gap list in the private store (implementation-catalog/
field_gaps_public_ops.csv): components of Workday's implementation tooling whose public load or export operation had
no field list in the map. Only operation names are kept, never component names, areas or flags, and only
operations of a (Public) web service that resolve to data/apis.parquet. The area comes from data/apis.parquet.
Tenant Build's own operations (tenantbuild/schemas.json) are added with role tenant_build. Rows are sorted HR, Finance, PSA, then the rest, so the capture covers those first. The same input gives the same bytes.
"""
import csv
import os
import re
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from kb import keys  # noqa: E402

ORDER = {'hr': 0, 'finance': 1, 'psa': 2, 'platform': 3}


def op_id(service, name):
    svc = re.sub(r'^\(Public\)\s*', '', service).strip().replace(' ', '_')
    op = re.sub(r'\s*\([^)]*\)\s*$', '', name).strip().replace(' ', '_')
    return f'{svc}.{op}'


def main(src):
    apis = pd.read_parquet(os.path.join(ROOT, 'data', 'apis.parquet'))
    area = dict(zip(apis.name, apis.area.str.lower()))
    rows, seen = [], set()
    with open(src, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if not r['web_service'].startswith('(Public)'):
                continue
            for role, col in (('load', 'load_op'), ('export', 'export_op')):
                if not r[col]:
                    continue
                o = op_id(r['web_service'], r[col])
                svc, op = o.split('.', 1)
                name = keys.slug(svc) + '_' + keys.slug(op)
                if name in area and (o, role) not in seen:
                    seen.add((o, role))
                    rows.append(dict(area=area[name], op_id=o, role=role))
    # the operations Tenant Build sends (tenantbuild/schemas.json), so it can check requests against the same lists
    import json
    for o in json.load(open(os.path.join(ROOT, 'tenantbuild', 'schemas.json')))['operations']:
        svc, op = o.split('.', 1)
        name = keys.slug(svc) + '_' + keys.slug(op)
        if name in area and (o, 'tenant_build') not in seen:
            seen.add((o, 'tenant_build'))
            rows.append(dict(area=area[name], op_id=o, role='tenant_build'))
    rows.sort(key=lambda r: (ORDER.get(r['area'], 9), r['op_id'], r['role']))
    with open(os.path.join(HERE, 'ops_public.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['area', 'op_id', 'role'], lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    print(f'{len(rows)} public load and export operations: ' +
          ', '.join(f'{a} {n}' for a, n in pd.Series([r["area"] for r in rows]).value_counts().items()))


if __name__ == '__main__':
    main(sys.argv[1])
