"""MAP-008: data/target_map.parquet, the Workday table each blueprint (target) table is built from.

One row per (area, Workday table, target table), read from the three committed crosswalks, so the explorer can show
the target table a business process lands in (via the tables it touches):
  HR       kb/snapshot/hr/data/target_schema_mapping.csv   workday_table_or_object -> target_table (free text; one row
                                                            per table named, the first primary, the rest 'part')
  PSA      blueprint/psa/crosswalk.csv                      psa_table <- workday_table_id (primary | merged)
  Finance  blueprint/finance/crosswalk.csv                  table.column <- workday_kb_table.column ('primary' when the
                                                            row or its key comes from the table, else 'reference')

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
    if 'out of scope' in text or 'archive only' in text:
        rows.append(dict(area='HR', table_name=wd, target_table='', target_detail=text, relation='out_of_scope',
                         note=r.get('transform_rule', '').strip(), source_file=HR))
        continue
    # "person + employment + assignment (+ person_contact/person_identity)": one row per table, the first is primary
    names = []
    for piece in re.split(r'\+|/|\bor\b', text):
        m = re.match(r'\s*\(?\s*([a-z_]{3,})', piece)
        if m and m.group(1) not in names:
            names.append(m.group(1))
    for i, n in enumerate(names):
        rows.append(dict(area='HR', table_name=wd, target_table=n, target_detail=text, relation='primary' if i == 0 else 'part',
                         note=r.get('transform_rule', '').strip(), source_file=HR))
for r in read(PSA):
    wd = r['workday_table_id'].strip()
    if wd and r['relation'] in ('primary', 'merged'):
        rows.append(dict(area='PSA', table_name=wd, target_table=r['psa_table'].strip(), target_detail=r['psa_table'].strip(),
                         relation=r['relation'], note=r.get('note', '').strip(), source_file=PSA))
# Finance maps columns: a target table is built from a Workday table only where its whole row ('*') or its key ('id')
# comes from it; any other column is a reference (a foreign key such as company_id <- company.id).
fin = {}
for r in read(FIN):
    wd, t, c = r['workday_kb_table'].strip(), r['table'].strip(), r['column'].strip()
    if wd and t:
        e = fin.setdefault((wd, t), {'cols': set(), 'own': False})
        e['cols'].add(c)
        e['own'] |= c in ('*', 'id') and (c == '*' or r['workday_kb_column'].strip() == 'id')
for (wd, t), e in fin.items():
    rows.append(dict(area='Finance', table_name=wd, target_table=t, target_detail=f"{t} ({', '.join(sorted(e['cols']))})",
                     relation='primary' if e['own'] else 'reference', note='', source_file=FIN))

df = pd.DataFrame(rows).drop_duplicates(['area', 'table_name', 'target_table', 'relation'])
df = df.sort_values(['area', 'table_name', 'target_table', 'relation']).reset_index(drop=True)
df.to_parquet(f'{out}/target_map.parquet', index=False)
print(f'target_map: {len(df)} rows ({", ".join(f"{a} {n}" for a, n in df.area.value_counts().sort_index().items())})')
