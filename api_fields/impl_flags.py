"""Two yes/no flags per operation from the implementation catalogue (MAP-035).

The catalogue (Implementation Components Detail, read from the demo tenant) stays in the private store: it is
Workday-derived and not cleared for the public repo. Each implementation component names the operation the
tooling loads it with and the operation it exports it with. This script keeps only operation names from our own
map (data/apis.parquet) and two flags, and records the source file by name and hash:

  impl_tooling  the operation is named as a load or export operation by at least one implementation component
  loader_only   the operation exports an object that the tooling loads only through a not-public implementation
                service: the object has no public load operation in the map, so a migration cannot load it
                through the public API and plans it as a manual or tooling load

Writes api_fields/impl_flags.csv (name, impl_tooling, loader_only; only operations with a flag) and
api_fields/impl_flags_source.json (source name, sha256, counts). pipeline/op_table_map.py copies the flags onto
data/apis.parquet.

Run:  python3 api_fields/impl_flags.py /mnt/project-files/implementation-catalog/components_vs_map.csv
"""
import csv, hashlib, json, os, sys
import pyarrow.parquet as pq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
OUT = os.path.join(ROOT, 'api_fields', 'impl_flags.csv')
SRC = os.path.join(ROOT, 'api_fields', 'impl_flags_source.json')


def main(path):
    raw = open(path, 'rb').read()
    rows = list(csv.DictReader(raw.decode('utf-8').splitlines()))
    names = set(pq.read_table(os.path.join(ROOT, 'data', 'apis.parquet'), columns=['name']).column('name').to_pylist())
    used, loader_only, no_op = set(), set(), 0
    for r in rows:
        load, export, public = r['load_in_map'].strip(), r['export_in_map'].strip(), r['public'].strip().lower() == 'true'
        used.update(x for x in (load, export) if x)
        if not public and not load:
            if export: loader_only.add(export)
            else: no_op += 1
    unknown = sorted((used | loader_only) - names)
    if unknown: sys.exit(f'{len(unknown)} operations are not in data/apis.parquet, e.g. {unknown[:3]}')
    with open(OUT, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['name', 'impl_tooling', 'loader_only'])
        for n in sorted(used | loader_only):
            w.writerow([n, str(n in used).lower(), str(n in loader_only).lower()])
    meta = dict(
        _comment='Source of api_fields/impl_flags.csv (MAP-035). The catalogue stays in the private project store; '
                 'only operation names from data/apis.parquet and two yes/no flags are published.',
        source='components_vs_map.csv (implementation catalogue, private project store)',
        sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw),
        components=len(rows), impl_tooling_operations=len(used), loader_only_operations=len(loader_only),
        loader_only_objects_without_operation=no_op)
    with open(SRC, 'w') as f:
        json.dump(meta, f, indent=2); f.write('\n')
    print({k: v for k, v in meta.items() if not k.startswith('_')})


if __name__ == '__main__':
    main(sys.argv[1])
