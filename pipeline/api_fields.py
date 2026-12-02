"""MAP-019: publish the API field layer, data/api_fields.parquet.

    python3 pipeline/api_fields.py data

One row per request or response field of the essential migration operations: Finance from the Finance KB snapshot
(kb/snapshot/finance/apis/op_fields.csv, FIN-017), HR and PSA from api_fields/fields_hr_psa.csv (api_fields/capture.py).
Both were read from Workday's published service schemas in the public API directory, so source is
public_api_directory and version says which schema version. The rows describe the published interface, not what a
tenant has configured; nothing comes from a tenant. areas lists the migration lists (api_fields/ops.csv) that name the
operation. In the explorer's SQL tab:

    select field_path, xsd_type, required from fld
    where op_id = 'Financial_Management.Get_Journals' and direction = 'response' and kind = 'value'
      and field_path like '%Journal_Entry_Line_Data/%' order by field_path

Fails when an operation in api_fields/ops.csv has no field row, or a field's op_id does not resolve to data/apis.parquet.
"""
import csv
import os
import re
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
from kb import keys  # noqa: E402

FILES = [os.path.join(ROOT, 'kb', 'snapshot', 'finance', 'apis', 'op_fields.csv'), os.path.join(ROOT, 'api_fields', 'fields_hr_psa.csv')]
OPS = os.path.join(ROOT, 'api_fields', 'ops.csv')


def catalog_name(op_id):
    svc, op = op_id.split('.', 1)
    return keys.slug(svc) + '_' + keys.slug(op)


def main(data):
    with open(OPS, newline='', encoding='utf-8') as f:
        ops = list(csv.DictReader(f))
    areas = {}
    for r in ops:
        areas.setdefault(r['op_id'], set()).add(r['area'])
    frames = [pd.read_csv(p, dtype=str, keep_default_na=False) for p in FILES]
    df = pd.concat(frames, ignore_index=True).drop_duplicates(['op_id', 'direction', 'field_path'])
    names = set(pd.read_parquet(os.path.join(data, 'apis.parquet')).name)
    bad = sorted({o for o in df.op_id if catalog_name(o) not in names})
    if bad:
        sys.exit(f'api_fields: op_ids not in apis.parquet: {bad}')
    missing = sorted(set(areas) - set(df.op_id))
    if missing:
        sys.exit(f'api_fields: operations in api_fields/ops.csv with no field rows: {missing}')
    df = df[df.op_id.isin(areas)]
    out = pd.DataFrame(dict(
        op_id=df.op_id, api_name=df.op_id.map(catalog_name), areas=df.op_id.map(lambda o: sorted(areas[o])),
        direction=df.direction, field_path=df.field_path, field_name=df.field_path.str.rsplit('/', n=1).str[-1].str.lstrip('@'),
        depth=df.depth.astype(int), kind=df.kind, xsd_type=df.xsd_type, min_occurs=df.min_occurs.astype(int), max_occurs=df.max_occurs,
        required=df.required == 'True', in_choice=df.in_choice == 'True',
        version=df.source.map(lambda s: re.search(r'v\d+\.\d+', s).group(0)),
        source='public_api_directory', confidence='high'))
    out = out.sort_values(['op_id', 'direction', 'field_path'], kind='stable').reset_index(drop=True)
    out.to_parquet(os.path.join(data, 'api_fields.parquet'), index=False)
    print(f'api_fields: {len(out)} fields for {out.op_id.nunique()} operations')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data'))
