"""MAP-019: request and response fields of the essential HR and PSA migration operations.
MAP-034: and of the public load and export operations in api_fields/ops_public.csv.

    python3 api_fields/capture.py <schema_dir>
    python3 api_fields/capture.py --public <cache_dir>

Reads api_fields/ops.csv (areas hr and psa) and Workday's published service schemas in <schema_dir>
(<Service>.xsd and <Service>.wsdl, v45.2, from the public API directory:
community.workday.com/sites/default/files/file-hosting/productionapi/<Service>/v45.2/). The schemas are not
committed. Writes api_fields/fields_hr_psa.csv with the same columns and rules as the Finance KB's
apis/op_fields.csv (FIN-017), whose extractor this reuses. Field names, paths, types and occurrence only, never a
value; nothing comes from a tenant. The same input gives the same bytes.

--public reads api_fields/ops_public.csv and fetches each service's published schema at run time into <cache_dir>
(a file already there is reused; the cache is never committed). It writes api_fields/fields_public.parquet (the columns of data/api_fields.parquet)
and api_fields/coverage_public.csv (per area: operations listed, captured, and not in the published schema), and
lists the operations it could not capture in api_fields/not_captured_public.csv.
"""
import csv
import importlib.util
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_spec = importlib.util.spec_from_file_location('fin_extract', ROOT / 'blueprint/finance/api_fields/extract.py')
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)


DIRECTORY = 'https://community.workday.com/sites/default/files/file-hosting/productionapi/{svc}/{v}/{svc}.{ext}'


def fetch(cache, svc):
    """The published <svc>.xsd and <svc>.wsdl in cache, downloaded from the public API directory when missing."""
    for ext in ('xsd', 'wsdl'):
        path = cache / f'{svc}.{ext}'
        if path.exists() and path.stat().st_size:
            continue
        url = DIRECTORY.format(svc=svc, v=ex.VERSION, ext=ext)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    body = r.read()
                break
            except OSError as e:
                if attempt == 3:
                    raise SystemExit(f'cannot fetch {url}: {e}')
                time.sleep(2 ** attempt)
        tmp = path.with_suffix('.part')
        tmp.write_bytes(body)
        tmp.replace(path)
    return cache / f'{svc}.xsd', cache / f'{svc}.wsdl'


def write_parquet(rows, area):
    """api_fields/fields_public.parquet: one row per field, the columns and types of data/api_fields.parquet."""
    import pandas as pd
    df = pd.DataFrame(rows, columns=ex.FIELDS)
    out = pd.DataFrame(dict(
        op_id=df.op_id, area=df.op_id.map(area), direction=df.direction, field_path=df.field_path,
        field_name=df.field_path.str.rsplit('/', n=1).str[-1].str.lstrip('@'), depth=df.depth.astype(int), kind=df.kind,
        xsd_type=df.xsd_type, min_occurs=df.min_occurs.astype(int), max_occurs=df.max_occurs.astype(str),
        required=df.required.astype(str) == 'True', in_choice=df.in_choice.astype(str) == 'True',
        version=ex.VERSION, source='public_api_directory', confidence='high'))
    out = out.drop_duplicates(['op_id', 'direction', 'field_path']).sort_values(['op_id', 'direction', 'field_path'], kind='stable')
    out.reset_index(drop=True).to_parquet(HERE / 'fields_public.parquet', index=False, compression='zstd')


def public(cache):
    cache.mkdir(parents=True, exist_ok=True)
    with open(HERE / 'ops_public.csv', newline='', encoding='utf-8') as f:
        listed = list(csv.DictReader(f))
    area = {}
    for r in listed:
        area.setdefault(r['op_id'], r['area'])
    schemas, rows, missing, done = {}, [], [], set()
    for op_id in area:
        svc, op = op_id.split('.', 1)
        if svc not in schemas:
            schemas[svc] = ex.Schema(*fetch(cache, svc))
        sch = schemas[svc]
        if op not in sch.ops:
            missing.append(op_id)
            continue
        done.add(op_id)
        for direction, el in zip(('request', 'response'), sch.ops[op]):
            if el:
                rows.extend(ex.flatten(sch, op_id, direction, sch.elements[el], ex.VERSION))
    write_parquet(rows, area)
    with open(HERE / 'not_captured_public.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['area', 'op_id', 'reason'])
        w.writerows([area[o], o, f'Not an operation of the published {ex.VERSION} service schema'] for o in sorted(missing))
    listed_n, done_n = Counter(area.values()), Counter(area[o] for o in done)
    with open(HERE / 'coverage_public.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['area', 'operations_listed', 'operations_captured', 'not_in_published_schema', 'pct_captured'])
        for a in sorted(listed_n, key=lambda a: ({'hr': 0, 'finance': 1, 'psa': 2}.get(a, 9), a)):
            w.writerow([a, listed_n[a], done_n[a], listed_n[a] - done_n[a], round(100 * done_n[a] / listed_n[a])])
    print(f'{len(rows)} fields for {len(done)} of {len(area)} public operations; not in the {ex.VERSION} schemas: {len(missing)}')
    return 0


def main(argv):
    if argv[:1] == ['--public']:
        return public(Path(argv[1]))
    sdir = Path(argv[0])
    with open(HERE / 'ops.csv', newline='', encoding='utf-8') as f:
        ops = sorted({r['op_id'] for r in csv.DictReader(f) if r['area'] in ('hr', 'psa')})
    schemas, rows, missing = {}, [], []
    for op_id in ops:
        svc, op = op_id.split('.', 1)
        if svc not in schemas:
            schemas[svc] = ex.Schema(sdir / f'{svc}.xsd', sdir / f'{svc}.wsdl')
        sch = schemas[svc]
        if op not in sch.ops:
            missing.append(op_id)
            continue
        for direction, el in zip(('request', 'response'), sch.ops[op]):
            if el:
                rows.extend(ex.flatten(sch, op_id, direction, sch.elements[el], ex.VERSION))
    with open(HERE / 'fields_hr_psa.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=ex.FIELDS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    print(f'{len(rows)} fields for {len(ops) - len(missing)} operations; not in the {ex.VERSION} WSDL: {missing}')
    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
