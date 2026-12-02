"""MAP-009: migration field coverage, data/migration_coverage.parquet.

    python3 pipeline/migration_coverage.py data

One row per target column of the Finance schema (blueprint/finance/schema.sql), the PSA schema
(kb/snapshot/psa/data_model/postgres_schema.sql) and the HR schema (blueprint/hr/schema.sql plus the shared core tables
in blueprint/core/migrations whose comment names HR as owner, MAP-031). The HR KB's target_schema_mapping.csv says
which Workday objects feed each HR target table; each HR column is then matched like a PSA one. Each row says
what would feed the column in a migration from Workday:

  web_service   a response field of an essential Get operation (data/api_fields.parquet, MAP-019)
  data_lake     a catalog column of the Workday table, readable through the Data Lake (dl_eligible in columns.parquet)
  raas_report   no bulk operation; the PSA KB documents a custom report (RaaS) as the read path
  none          nothing found

Matching order: the Finance hand map (kb/snapshot/finance/apis/op_field_map.csv, FIN-017) and the Finance crosswalk
(blueprint/finance/crosswalk.csv) first, then a name match of the target column against the response fields of the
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
FEEDS = ('web_service', 'raas_report', 'data_lake', 'none')


def norm(name):
    """Comparable form of a column or field name: lower case, no _id/_reference/_data suffix, no punctuation."""
    s = re.sub(r'[^a-z0-9]+', '_', str(name).lower()).strip('_')
    s = re.sub(r'_(id|reference|data|ids|wid)$', '', s)
    s = re.sub(r'^(is|has)_', '', s)
    return s


def sql_tables(text, upper):
    """{table: [columns]} from CREATE TABLE statements (PSA uses upper case keywords)."""
    out = {}
    kw = 'CREATE TABLE' if upper else 'create table'
    for m in re.finditer(kw + r' (\w+) \((.*?)\n?\);', text, re.S):
        body = re.sub(r'--[^\n]*', '', m.group(2))
        cols = []
        for part in re.split(r',(?![^()]*\))', body):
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

    def match(self, column, wd_tables, wd_column=None, skip=None, ops=None):
        """(feed, op_id, field_path, workday_table, workday_column, basis) for one target column, or None.
        skip: a regex of response-field paths that describe something other than the record (HR_SIDE)."""
        keys = {norm(column)} | ({norm(wd_column)} if wd_column else set())
        keys.discard('')
        for o in (ops if ops is not None else self.ops_for(wd_tables)):
            hits = sorted((len(p), p) for n, p in self.fields[o] if n in keys and not (skip and re.search(skip, p)))
            if hits:
                return 'web_service', o, hits[0][1], '', '', 'api_field'
        for t in sorted(wd_tables):
            for k in sorted(keys):
                if k in self.catalog.get(t, {}):
                    c, dl = self.catalog[t][k]
                    return ('data_lake' if dl else 'none'), '', '', t, c, 'catalog_column'
        return None


def op_noun(op_id):
    """'Staffing.Get_Positions' -> 'positions'."""
    return re.sub(r'^get_', '', op_id.split('.', 1)[1].lower())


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


HR_SQL = [os.path.join(ROOT, 'blueprint', 'hr', 'schema.sql')]
CORE_SQL = os.path.join(ROOT, 'blueprint', 'core', 'migrations')
# HR tables the new system fills itself: history projections, audit and search stores, settings and exceptions.
HR_SYSTEM = {'approval_setting': 'Setting of the new system', 'manager_source_exception': 'Exception list the new system keeps',
             'field_sensitivity': 'Register of the new system', 'access_log': 'New audit stream',
             'doc_chunk': 'New: search index of documents', 'org_closure': 'Derived by the new system from org_unit parents'}
# Get_Workers returns many worker sub-records whose common field names (status, currency, code) describe the
# sub-record, not the worker: a development item's status is not the employment status. HR matches keep only the
# record's own sections, and leave out the plan and side records inside them. HR only, so Finance and PSA stay as
# they were.
HR_SIDE = (r'/Worker_Data/(?!(?:Worker_ID|User_ID|Employment_Data|Compensation_Data|Personal_Data|Organization_Data)\b)'
           r'|^/Response_Data/Calculated_Time_Block|Military_Service|Stock_Plan|Commission_Plan|Bonus_Plan|Allowance_Plan|Payroll_Reporting|Related_Person')
HR_GENERATED = GENERATED | {'event_id', 'recorded_during', 'bp_instance_id', 'bp_task_id', 'source_request_id', 'leave_request_id',
                             'auth_user_id', 'source', 'declared_by', 'declared_via_agent', 'declared_at', 'purpose'}
# The worker's own satellite tables: the HR KB names them inside the worker row's parenthetical or not at all.
HR_EXTRA = {'person_bank_account': {'worker'}, 'person_statutory': {'worker'}, 'person_special_category': {'worker'},
            'employment_status': {'worker'}}
# Target tables whose own Workday read is named differently: org_unit is Get_Organizations.
HR_OWN_OPS = {'org_unit': ['Human_Resources.Get_Organizations'], 'org_closure': ['Human_Resources.Get_Organizations']}


def hr_generated(c):
    return c in HR_GENERATED or c.endswith('_event_id')


def hr_tables():
    """{table: [columns]} for HR: blueprint/hr/schema.sql and the shared core tables whose comment names HR as owner,
    with every ALTER TABLE ... ADD COLUMN applied (security/sensitivity/columns.py reads the DDL)."""
    sys.path.insert(0, os.path.join(ROOT, 'security', 'sensitivity'))
    import columns as C
    core, owners = {}, {}
    for f in sorted(os.listdir(CORE_SQL)):
        if f.endswith('.sql'):
            text = open(os.path.join(CORE_SQL, f), encoding='utf-8').read()
            C.columns_in(text, core)
            # '(owner: HR)' or 'Owner: HR.' anywhere in the table comment
            for m in re.finditer(r"comment on table (\w+) is '[^']*?\bowner: ?(\w+)", text, re.I):
                owners[m.group(1)] = m.group(2)
    out = {t: cs for t, cs in core.items() if owners.get(t, '').lower() == 'hr'}
    hr_only = {}
    for f in HR_SQL:
        C.columns_in(open(f, encoding='utf-8').read(), hr_only)
    assert not set(hr_only) & set(out), 'an HR table is defined both in the core and in blueprint/hr'
    out.update(hr_only)
    return out


def hr(src):
    """One row per HR target column. The HR KB maps Workday objects to target tables (target_schema_mapping.csv);
    each column is matched against the Get operations and catalog columns of those objects, as for PSA."""
    with open(HR_MAP, newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    tables = hr_tables()
    objs = defaultdict(set)
    for r in rows:
        # every HR table the row names, also inside parentheses ('(+ person_contact/person_identity/...)')
        words = set(re.findall(r'[a-z_]+', r['target_table']))
        for t in tables:
            if t in words or (t.startswith('person_') and t[7:] in words):
                objs[t].add(r['workday_table_or_object'])
    out = []
    for t, cs in sorted(tables.items()):
        system = HR_SYSTEM.get(t) or ('History kept by the new system' if t.endswith('_history') else '')
        wd = {x for x in objs.get(t, set()) | HR_EXTRA.get(t, set()) | {t} if x in src.tables}
        # an operation named for the table itself (Get_Positions for position) is the only one asked, so a
        # position's location comes from the position, not from the worker in it
        own = HR_OWN_OPS.get(t) or [o for o in src.ops_for(wd) if op_noun(o) in (t, t + 's', re.sub(r'y$', 'ies', t))]
        obj = ', '.join(sorted(wd))
        for c in cs:
            if system or hr_generated(c):
                out.append(row('hr', t, c, True, obj, note=system or 'Generated by the new system'))
                continue
            m = src.match(c, wd, skip=HR_SIDE, ops=own or None) if wd else None
            if m:
                feed, op, fp, wt, wc, basis = m
                out.append(row('hr', t, c, False, obj, feed, op, fp, wt, wc, basis))
            else:
                out.append(row('hr', t, c, False, obj))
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
