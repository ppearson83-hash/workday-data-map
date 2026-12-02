"""MAP-009: migration field coverage, data/migration_coverage.parquet.

    python3 pipeline/migration_coverage.py data

One row per target column of the Finance schema (blueprint/finance/schema.sql) and the PSA schema
(kb/snapshot/psa/data_model/postgres_schema.sql), and one row per target table named in the HR KB's
target_schema_mapping.csv (the HR mapping is at table level, so those rows have target_column '*'). Each row says
what would feed the column in a migration from Workday:

  web_service   a response field of an essential Get operation (data/api_fields.parquet, MAP-019)
  data_lake     a catalog column of the Workday table, readable through the Data Lake (dl_eligible in columns.parquet)
  raas_report   no bulk operation; a custom report (RaaS) is the read path
  defaulted     not read from Workday: the loader or the new system sets it (configuration, audit streams, constants)
  none          nothing found

Matching order: the Finance hand map (kb/snapshot/finance/apis/op_field_map.csv, FIN-017), the Finance migration map
(blueprint/finance/migration_map.csv, MAP-030; target_column '*' covers the table's remaining columns) and the Finance
crosswalk (blueprint/finance/crosswalk.csv) first, then a name match of the target column against the response fields of the
Get operations for the Workday tables the target table replaces, then against those tables' catalog columns.
generated marks columns the new system creates itself (ids, timestamps, attributes, embeddings); they count as
'none' but are left out of the per-table percentages and the worklist. Every row is a mapping guess: source is
'inferred'; confidence is medium for the hand map and crosswalk, low for a name match.
"""
import csv
import os
import re
import sys
from collections import defaultdict

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
FIN_SQL = os.path.join(ROOT, 'blueprint', 'finance', 'schema.sql')
FIN_XWALK = os.path.join(ROOT, 'blueprint', 'finance', 'crosswalk.csv')
FIN_MAP = os.path.join(ROOT, 'kb', 'snapshot', 'finance', 'apis', 'op_field_map.csv')
FIN_MIG = os.path.join(ROOT, 'blueprint', 'finance', 'migration_map.csv')
PSA_SQL = os.path.join(ROOT, 'kb', 'snapshot', 'psa', 'data_model', 'postgres_schema.sql')
HR_MAP = os.path.join(ROOT, 'kb', 'snapshot', 'hr', 'data', 'target_schema_mapping.csv')

GENERATED = {'id', 'created_at', 'updated_at', 'attributes', 'embedding', 'idempotency_key', 'export_id', 'load_batch_id'}
# PSA KB, apis/apis.md "Gaps that need RaaS ...": bulk reads with no Get operation.
PSA_RAAS = {'billable_transaction': 'Billable transactions and billing lines have no bulk read (REST reads one by id); PSA KB names a custom report (RaaS) or the Data Lake',
            'project_transaction': 'Project actuals: no single Workday object; PSA KB names a custom report (RaaS)'}
PSA_NONE = {'timesheet': 'No time sheet object in Workday (implied by the Enter Time process)',
            'rate_card_line': 'Rate sheet lines and rules are not in the catalog or the essential operations',
            'worker_skill': 'Not in the catalog', 'ai_embedding': 'New: no Workday source', 'approval_task': 'Business process inbox: not in the catalog',
            'event_log': 'New audit stream; Workday event history is not migrated column by column'}
# Sub-records that repeat a common field name (manager, location, company) for something other than the record itself.
SIDE = r'Review|History|Education|Qualification|Management_Chain|Tax_ID|Validation|Phase_Data|Task_Data|Audit|Attachment|Remittance'
FEEDS = ('web_service', 'raas_report', 'data_lake', 'defaulted', 'none')


def norm(name):
    """Comparable form of a column or field name: lower case, no _id/_reference/_data suffix, no punctuation."""
    s = re.sub(r'[^a-z0-9]+', '_', str(name).lower()).strip('_')
    s = re.sub(r'_(id|reference|data|ids|wid)$', '', s)
    s = re.sub(r'^(is|has)_', '', s)
    return s


def split_top(body):
    """Split a CREATE TABLE body on the commas that are not inside parentheses (nested ones included)."""
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == ',' and depth == 0:
            parts.append(''.join(cur))
            cur = []
            continue
        depth += (ch == '(') - (ch == ')')
        cur.append(ch)
    parts.append(''.join(cur))
    return parts


def sql_tables(text, upper):
    """{table: [columns]} from CREATE TABLE statements (PSA uses upper case keywords)."""
    out = {}
    kw = 'CREATE TABLE' if upper else 'create table'
    for m in re.finditer(kw + r' (\w+) \((.*?)\n?\);', text, re.S):
        body = re.sub(r'--[^\n]*', '', m.group(2))
        cols = []
        for part in split_top(body):
            w = part.strip().split()
            if w and w[0].lower() not in ('check', 'unique', 'primary', 'foreign', 'constraint', 'exclude') and not w[0].startswith('('):
                cols.append(w[0])
        out[m.group(1)] = cols
    return out


class Sources:
    def __init__(self, data):
        f = pd.read_parquet(os.path.join(data, 'api_fields.parquet'))
        f = f[(f.direction == 'response') & f.op_id.str.contains(r'\.Get_') & f.kind.isin(['value', 'reference'])
              & f.field_path.str.startswith('/Response_Data/') & ~f.field_path.str.contains(SIDE)]
        self.fields = defaultdict(list)  # op_id -> [(norm, field_path)]
        for r in f.itertuples():
            self.fields[r.op_id].append((norm(r.field_name), r.field_path))
        self.get_ops = sorted(self.fields)
        apis = pd.read_parquet(os.path.join(data, 'apis.parquet'))
        by_name = {r.name: list(r.tables) for r in apis.itertuples()}
        names = dict(zip(f.op_id, f.api_name))
        self.op_tables = {o: set(by_name.get(names[o], [])) for o in self.get_ops}
        cols = pd.read_parquet(os.path.join(data, 'columns.parquet'))
        self.catalog = defaultdict(dict)  # table -> {norm: (column, dl_eligible)}
        for r in cols.itertuples():
            self.catalog[r.table_name].setdefault(norm(r.column_name), (r.column_name, r.dl_eligible == 'Yes'))
        self.tables = set(cols.table_name)

    def ops_for(self, wd_tables):
        """Essential Get operations that read one of these Workday tables (catalog link or operation noun)."""
        out = []
        for o in self.get_ops:
            noun = re.sub(r'^get_', '', o.split('.', 1)[1].lower())
            nouns = {noun, noun.rstrip('s'), re.sub(r'ies$', 'y', noun)}
            if self.op_tables[o] & wd_tables or nouns & wd_tables or any(t in nouns or t + 's' == noun for t in wd_tables):
                out.append(o)
        return out

    def match(self, column, wd_tables, wd_column=None):
        """(feed, op_id, field_path, workday_table, workday_column, basis) for one target column, or None."""
        keys = {norm(column)} | ({norm(wd_column)} if wd_column else set())
        keys.discard('')
        for o in self.ops_for(wd_tables):
            hits = sorted((len(p), p) for n, p in self.fields[o] if n in keys)
            if hits:
                return 'web_service', o, hits[0][1], '', '', 'api_field'
        for t in sorted(wd_tables):
            for k in sorted(keys):
                if k in self.catalog.get(t, {}):
                    c, dl = self.catalog[t][k]
                    return ('data_lake' if dl else 'none'), '', '', t, c, 'catalog_column'
        return None


def row(area, table, column, generated, wd_object, feed='none', op_id='', field='', wd_table='', wd_column='', basis='none',
        confidence='low', note=''):
    assert feed in FEEDS
    return dict(area=area, target_table=table, target_column=column, generated=generated, workday_object=wd_object,
                feed_type=feed, op_id=op_id or None, response_field=field or None, workday_table=wd_table or None,
                workday_column=wd_column or None, match_basis=basis, dl_eligible=(feed == 'data_lake'),
                source='inferred', confidence=confidence, note=note or None)


def finance(src):
    cols = sql_tables(open(FIN_SQL, encoding='utf-8').read(), upper=False)
    with open(FIN_MAP, newline='', encoding='utf-8') as f:
        hand = {(r['target_table'], r['target_column']): r for r in csv.DictReader(f)}
    with open(FIN_MIG, newline='', encoding='utf-8') as f:
        mig = {(r['target_table'], r['target_column']): r for r in csv.DictReader(f)}
    xw, xw_table = {}, defaultdict(set)
    with open(FIN_XWALK, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r['column'] == '*':
                for t in re.findall(r'[a-z_]+', r['workday_kb_table'] or ''):
                    xw_table[r['table']].add(t)
            else:
                xw[(r['table'], r['column'])] = r
    out = []
    for t, cs in cols.items():
        wd = set(xw_table.get(t, ())) | {t}
        for c in cs:
            gen = c in GENERATED
            h = hand.get((t, c))
            if h:
                if h['source_kind'] == 'api':
                    out.append(row('finance', t, c, False, h['op_id'].split('.', 1)[1], 'web_service', h['op_id'], h['field_path'],
                                   basis='api_field', confidence='medium', note=h['transform']))
                else:
                    out.append(row('finance', t, c, h['source_kind'] == 'system', '', confidence='medium', note=h['transform']))
                continue
            g = mig.get((t, c)) or (None if gen else mig.get((t, '*')))
            if g:
                op = g['op_id']
                wt, wc = g['workday_table'], g['workday_column']
                out.append(row('finance', t, c, False, op.split('.', 1)[1] if op else (wt or ''), g['feed_type'], op, g['response_field'],
                               wt, wc, basis='hand_map', confidence='medium', note=g['note']))
                continue
            x = xw.get((t, c))
            wd_t = {x['workday_kb_table']} if x and x['workday_kb_table'] else set()
            m = src.match(c, wd | wd_t, x['workday_kb_column'] if x else None) if not gen else None
            if m:
                feed, op, fp, wt, wc, basis = m
                conf = 'medium' if x and x['workday_kb_column'] and basis == 'catalog_column' else 'low'
                out.append(row('finance', t, c, False, ', '.join(sorted(wd_t or wd & src.tables)), feed, op, fp, wt, wc, basis, conf,
                               x['note'] if x else ''))
            else:
                out.append(row('finance', t, c, gen, ', '.join(sorted(wd_t or wd & src.tables)), note=(x['note'] if x else '')))
    return out


def psa(src):
    text = open(PSA_SQL, encoding='utf-8').read()
    cols = sql_tables(text, upper=True)
    wd_of = {}
    for m in re.finditer(r"COMMENT ON TABLE (\w+) IS '(.*?)';", text):
        part = m.group(2).split('Workday:', 1)[1] if 'Workday:' in m.group(2) else ''
        part = re.split(r'GAP', part)[0]
        wd_of[m.group(1)] = {t for t in re.findall(r'[a-z][a-z0-9_]+', part) if t in src.tables}
    out = []
    for t, cs in cols.items():
        wd = wd_of.get(t, set())
        for c in cs:
            gen = c in GENERATED
            obj = ', '.join(sorted(wd))
            if gen:
                out.append(row('psa', t, c, True, obj, note='Generated by the new system'))
            elif t in PSA_NONE:
                out.append(row('psa', t, c, False, obj, note=PSA_NONE[t]))
            elif t in PSA_RAAS:
                out.append(row('psa', t, c, False, obj, 'raas_report', basis='documented_gap', confidence='medium', note=PSA_RAAS[t]))
            else:
                m = src.match(c, wd)
                if m:
                    feed, op, fp, wt, wc, basis = m
                    out.append(row('psa', t, c, False, obj, feed, op, fp, wt, wc, basis))
                else:
                    out.append(row('psa', t, c, False, obj))
    return out


def hr(src):
    with open(HR_MAP, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    objs = defaultdict(list)
    for r in rows:
        text = r['target_table']
        while re.search(r'\([^()]*\)', text):
            text = re.sub(r'\([^()]*\)', ' ', text)
        for piece in re.split(r'\s*(?:\+| or | / )\s*', text):
            m = re.match(r'[a-z_]+(?:/[a-z_]+)?', piece.strip())
            if m:
                objs[m.group(0)].append(r['workday_table_or_object'])
    out = []
    for t in sorted(objs):
        wd = sorted(set(objs[t]))
        ops = src.ops_for(set(wd))
        cat = [x for x in wd if x in src.tables]
        if ops:
            out.append(row('hr', t, '*', False, ', '.join(wd), 'web_service', ops[0], basis='api_operation',
                           note=f'Table-level: {len(src.fields[ops[0]])} response fields of {ops[0]}'))
        elif cat:
            out.append(row('hr', t, '*', False, ', '.join(wd), 'data_lake', wd_table=cat[0], basis='catalog_table',
                           note='Table-level: catalog table readable through the Data Lake'))
        else:
            out.append(row('hr', t, '*', t == 'event_log', ', '.join(wd), note='Table-level: no essential operation or catalog table'))
    return out


def main(data):
    src = Sources(data)
    df = pd.DataFrame(finance(src) + psa(src) + hr(src))
    dup = df[df.duplicated(['area', 'target_table', 'target_column'], keep=False)]
    if len(dup):
        sys.exit(f'migration_coverage: duplicate target columns: {dup[["area", "target_table", "target_column"]].values.tolist()[:5]}')
    df.to_parquet(os.path.join(data, 'migration_coverage.parquet'), index=False)
    s = df[~df.generated].groupby(['area', 'feed_type']).size().unstack(fill_value=0)
    print(f'migration_coverage: {len(df)} rows\n{s.to_string()}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data'))
