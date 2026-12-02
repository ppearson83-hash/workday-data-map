"""MAP-008: data/target_map.parquet, the Workday table each blueprint (target) table is built from.

One row per (area, Workday table, target table), read from the three committed crosswalks, so the explorer can show
the target table a business process lands in (via the tables it touches):
  HR       kb/snapshot/hr/data/target_schema_mapping.csv   workday_table_or_object -> target_table (free text)
  PSA      blueprint/psa/crosswalk.csv                      psa_table <- workday_table_id (primary | merged)
  Finance  blueprint/finance/crosswalk.csv                  table.column <- workday_kb_table.column

Every row says which file it came from. No tenant data is read. Deterministic.
Usage: python3 pipeline/targets.py data
"""
import csv, os, re, sys
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1] if len(sys.argv) > 1 else 'data'
HR = 'kb/snapshot/hr/data/target_schema_mapping.csv'
PSA = 'blueprint/psa/crosswalk.csv'
FIN = 'blueprint/finance/crosswalk.csv'


def read(rel):
    with open(os.path.join(ROOT, rel), newline='') as f:
        return list(csv.DictReader(f))


rows = []
for r in read(HR):
    wd, text = r['workday_table_or_object'].strip(), r['target_table'].strip()
    if not wd or not text:
        continue
    m = re.match(r'[a-z_]+', text)
    out_of_scope = 'out of scope' in text or 'archive only' in text
    rows.append(dict(area='HR', table_name=wd, target_table='' if out_of_scope or not m else m.group(0),
                     target_detail=text, relation='out_of_scope' if out_of_scope else 'primary',
                     note=r.get('transform_rule', '').strip(), source_file=HR))
for r in read(PSA):
    wd = r['workday_table_id'].strip()
    if wd and r['relation'] in ('primary', 'merged'):
        rows.append(dict(area='PSA', table_name=wd, target_table=r['psa_table'].strip(), target_detail=r['psa_table'].strip(),
                         relation=r['relation'], note=r.get('note', '').strip(), source_file=PSA))
fin = {}
for r in read(FIN):
    wd, t = r['workday_kb_table'].strip(), r['table'].strip()
    if wd and t:
        fin.setdefault((wd, t), []).append(r['column'].strip())
for (wd, t), cols in fin.items():
    rows.append(dict(area='Finance', table_name=wd, target_table=t, target_detail=f"{t} ({', '.join(sorted(set(cols)))})",
                     relation='primary', note='', source_file=FIN))

df = pd.DataFrame(rows).drop_duplicates(['area', 'table_name', 'target_table', 'relation'])
df = df.sort_values(['area', 'table_name', 'target_table', 'relation']).reset_index(drop=True)
df.to_parquet(f'{out}/target_map.parquet', index=False)
print(f'target_map: {len(df)} rows ({", ".join(f"{a} {n}" for a, n in df.area.value_counts().sort_index().items())})')
