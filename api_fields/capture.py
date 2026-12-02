"""MAP-019: request and response fields of the essential HR and PSA migration operations.

    python3 api_fields/capture.py <schema_dir>

Reads api_fields/ops.csv (areas hr and psa) and Workday's published service schemas in <schema_dir>
(<Service>.xsd and <Service>.wsdl, v45.2, from the public API directory:
community.workday.com/sites/default/files/file-hosting/productionapi/<Service>/v45.2/). The schemas are not
committed. Writes api_fields/fields_hr_psa.csv with the same columns and rules as the Finance KB's
apis/op_fields.csv (FIN-017), whose extractor this reuses. Field names, paths, types and occurrence only, never a
value; nothing comes from a tenant. The same input gives the same bytes.
"""
import csv
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_spec = importlib.util.spec_from_file_location('fin_extract', ROOT / 'blueprint/finance/api_fields/extract.py')
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)


def main(argv):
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
