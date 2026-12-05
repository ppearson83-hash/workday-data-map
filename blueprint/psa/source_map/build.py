"""PSA migration source map (PSA-015): where every column of a PSA-owned table comes from in Workday.

Writes blueprint/psa/source_map/source_map.csv (one row per column of every psa-owned table) and raas_reports.csv
(the custom reports the load needs where no read-only operation returns the data).

    python3 blueprint/psa/source_map/build.py           # rewrite both files
    python3 blueprint/psa/source_map/build.py --check   # exit 1 if a file is stale or a rule below is broken

Inputs, all public and already in the repo: the PSA schema (blueprint/psa/schema.sql via
security/sensitivity/columns.py), table ownership (blueprint/psa/ownership.csv), the Workday crosswalk
(blueprint/psa/crosswalk.csv), the extraction plan (data/extraction_plan.parquet: which read-only operation, if any,
returns each Workday table), the response fields of each SOAP operation (data/api_fields.parquet) and reviewed hand
corrections (overrides.csv). No tenant data is read or written.

Matching, per column, against the response fields of the operations that return the table's Workday tables
(primary table first, then merged ones):
  exact   the column name equals the field name, or x_id equals X_Reference, once the Workday entity prefix
          (Customer_Contract_Line_, Project_...) is dropped: confidence high.
  synonym a reviewed synonym (employment_id = Worker_Reference, start_date = Effective_Date, ...): medium, inferred.
  rest    the operation is a REST resource with no field list in the KB: the column is named by guess: low, inferred.
  raas    the Workday table has no read-only operation and is in a named custom report: medium, inferred.
  lake    no operation and no report: Data Lake, low, inferred.
  none    nothing returns it: the row says what the loader does instead (database default, null, or a manual step).
"""
from __future__ import annotations

import csv
import io
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from security.sensitivity.columns import all_columns  # noqa: E402

MAP_FILE = HERE / 'source_map.csv'
RAAS_FILE = HERE / 'raas_reports.csv'
OVERRIDES = HERE / 'overrides.csv'

MAP_HEADER = ['table', 'column', 'source_type', 'workday_table', 'op_id', 'field_path', 'raas_report',
              'confidence', 'inferred', 'default_or_step', 'rule', 'note']
SOURCE_TYPES = {'wws', 'rest', 'raas', 'data_lake', 'none'}
CONFIDENCE = {'high', 'medium', 'low'}

# Columns the database sets on every row: never read from Workday.
DB_SET = {
    'id': 'set by the database (gen_random_uuid); the Workday ID goes to the load key, not here',
    'created_at': 'set by the database at load time (now())',
    'updated_at': 'set by the database at load time (now())',
    'attributes': "'{}'; the loader keeps Workday fields with no column here (worktags, custom fields)",
}

# Reviewed synonyms: PSA column -> Workday field names (normalised: lower case, no separators).
SYNONYMS = {
    'employment_id': ['worker', 'assignedworker', 'resource'],
    'start_date': ['effectivedate', 'fromdate', 'periodstartdate', 'begindate'],
    'end_date': ['todate', 'periodenddate'],
    'currency': ['currency'],
    'name': ['name', 'title', 'descriptor'],
    'description': ['description', 'memo', 'comment'],
    'amount': ['extendedamount', 'totalamount', 'transactionamount', 'amount'],
    'total_amount': ['totalamount', 'invoiceamount', 'currentcontractamount', 'extendedamount'],
    'is_billable': ['billable'],
    'status': ['status', 'documentstatus', 'projectstatus', 'approvalstatus'],
    'unit_price': ['unitprice', 'unitcost', 'rate', 'billingrate'],
    'quantity': ['quantity', 'hours', 'calculatedquantity'],
    'code': ['id'],
    'contract_number': ['customercontractnumber', 'number'],
    'work_date': ['calculateddate', 'reporteddate', 'date'],
    'hours': ['calculatedquantity', 'quantity'],
    'comment': ['comment', 'memo'],
    'parent_id': ['parent', 'parentproject', 'superiorproject'],
    'manager_person_id': ['projectmanager', 'workerwhoownsproject', 'owner'],
    'project_manager_person_id': ['projectmanager', 'workerwhoownsproject'],
    'invoice_date': ['invoicedate'],
    'due_date': ['duedate'],
    'invoice_number': ['invoicenumber', 'id'],
    'period_start': ['fromdate', 'startdate', 'periodstartdate'],
    'period_end': ['todate', 'enddate', 'periodenddate'],
    'percent': ['percentcomplete', 'percent'],
    'payment_terms_days': ['paymentterms'],
    'po_number': ['ponumber', 'purchaseordernumber'],
    'customer_id': ['customer', 'billtocustomer', 'soldtocustomer'],
    'contract_id': ['customercontract'],
    'contract_line_id': ['customercontractline'],
    'task_id': ['projecttask', 'projectplantask', 'task'],
    'phase_id': ['projectphase', 'projectplanphase', 'phase'],
    'project_role_id': ['projectrole'],
    'service_item_id': ['salesitem'],
    'rate': ['rate', 'billingrate', 'unitprice'],
    'expense_date': ['expensedate', 'date'],
    'merchant': ['merchant'],
    'category': ['category', 'expenseitem', 'spendcategory'],
    'skill_id': ['competency', 'skill'],
}

# Custom reports (RaaS). The four PSA-015 areas are required (billable transactions, invoice proposals, utilisation,
# budget vs actual); PSA_Project_Time is added because calculated time blocks carry no project. `columns` routes PSA
# columns to a report field; `extra_fields` are what the report also needs (keys, the incremental-load date, figures
# the load reconciles against). Data source names are proposals: confirm each in the tenant before building it.
RAAS = [
    {'report': 'PSA_Billable_Transactions', 'area': 'billable transactions', 'workday_table': 'billing_line',
     'data_source': 'Billable Transactions (proposed)',
     'prompts': 'Company; Last Functionally Updated From/To',
     'why': 'No read-only SOAP operation returns billable transactions with their status and invoice link; the REST '
            'find_revenue_billable_transactions resource has no field list in the KB.',
     'columns': {'billable_transaction.project_id': 'Project', 'billable_transaction.employment_id': 'Worker',
                 'billable_transaction.contract_line_id': 'Customer_Contract_Line',
                 'billable_transaction.txn_date': 'Transaction_Date', 'billable_transaction.quantity': 'Quantity',
                 'billable_transaction.rate': 'Rate', 'billable_transaction.amount': 'Extended_Amount',
                 'billable_transaction.currency': 'Currency', 'billable_transaction.status': 'Billing_Status',
                 'billable_transaction.unbillable_reason': 'Unbillable_Reason',
                 'billable_transaction.invoice_line_id': 'Customer_Invoice_Line'},
     'extra_fields': 'Billable_Transaction_ID;Last_Functionally_Updated'},
    {'report': 'PSA_Invoice_Proposals', 'area': 'invoice proposals',
     'workday_table': 'customer_contract_line_invoice_application',
     'data_source': 'Customer Invoice Proposals (proposed)',
     'prompts': 'Company; Invoice Date From/To',
     'why': 'Invoice proposals and the contract-line-to-invoice application have no read-only operation.',
     'columns': {'invoice_line_source.invoice_line_id': 'Customer_Invoice_Line',
                 'invoice_line_source.billable_transaction_id': 'Billable_Transaction',
                 'invoice_line_source.amount': 'Applied_Amount'},
     'extra_fields': 'Invoice_Proposal_ID;Customer_Contract;Customer;Proposal_Date;Status;Total_Amount;Currency'},
    {'report': 'PSA_Utilisation', 'area': 'utilisation', 'workday_table': '',
     'data_source': 'Workers, with time blocks and resource forecast lines (proposed)',
     'prompts': 'Company; Period Start/End',
     'why': 'Workday computes utilisation in reports, not in a table; the load reconciles PSA capacity and billable '
            'hours against it.',
     'columns': {},
     'extra_fields': 'Worker;Employee_ID;Period_Start;Period_End;Scheduled_Hours;Reported_Hours;Billable_Hours;'
                     'Forecast_Hours;Utilisation_Percent'},
    {'report': 'PSA_Budget_vs_Actual', 'area': 'budget vs actual', 'workday_table': 'plan_entry_line',
     'data_source': 'Project plan entry lines with project actuals (proposed)',
     'prompts': 'Company; Project; Fiscal Period From/To',
     'why': 'Budget lines (plan entry lines), plan periods and project actuals have no read-only operation.',
     'columns': {'project_budget_line.project_id': 'Project', 'project_budget_line.phase_id': 'Project_Phase',
                 'project_budget_line.task_id': 'Project_Task', 'project_budget_line.project_role_id': 'Project_Role',
                 'project_budget_line.version': 'Plan_Version', 'project_budget_line.measure': 'Cost_Revenue_Type',
                 'project_budget_line.labor': 'Labor_Nonlabor', 'project_budget_line.period_start': 'Plan_Period_Start',
                 'project_budget_line.amount': 'Budget_Amount',
                 'project_budget_line.budget_version_id': 'Plan_Structure'},
     'extra_fields': 'Plan_Structure;Actual_Amount;Committed_Amount;Currency;Last_Functionally_Updated'},
    {'report': 'PSA_Project_Time', 'area': 'project time', 'workday_table': 'time_block',
     'data_source': 'Time Blocks, reported, with project worktags (proposed)',
     'prompts': 'Company; Date From/To',
     'why': 'Get_Calculated_Time_Blocks returns hours by worker and date but no project, task or role, so PSA time '
            'lines come from a report (PSA-016 loads time with it).',
     'columns': {'time_entry.employment_id': 'Worker', 'time_entry.work_date': 'Reported_Date',
                 'time_entry.hours': 'Quantity', 'time_entry.status': 'Status', 'time_entry.project_id': 'Project',
                 'time_entry.task_id': 'Project_Plan_Task', 'time_entry.project_role_id': 'Project_Role',
                 'time_entry.time_type': 'Time_Type', 'time_entry.is_billable': 'Billable',
                 'time_entry.comment': 'Comment'},
     'extra_fields': 'Time_Block_ID;Employee_ID;Last_Functionally_Updated'},
]
RAAS_COLUMNS = {k: (r['report'], r['workday_table'], f) for r in RAAS for k, f in r['columns'].items()}

# PSA-native tables (no Workday equivalent). One reason per table; every column becomes 'none' with this step.
NATIVE_STEP = 'PSA-native: no Workday source; starts empty and fills as people use PSA'


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9]', '', s.lower())


def column_defs() -> dict[tuple[str, str], str]:
    """(table, column) -> its definition text in blueprint/psa/schema.sql (defaults and NOT NULL kept)."""
    sql = (ROOT / 'blueprint/psa/schema.sql').read_text(encoding='utf-8')
    sql = re.sub(r'\$(\w*)\$.*?\$\1\$', '$$ $$', sql, flags=re.S)
    sql = re.sub(r"'(?:[^']|'')*'|--[^\n]*", lambda m: m.group(0) if m.group(0).startswith("'") else ' ', sql)
    defs = {}
    for m in re.finditer(r'CREATE TABLE (?:IF NOT EXISTS )?([\w."]+)\s*\(', sql, flags=re.I):
        table = m.group(1).split('.')[-1].strip('"').lower()
        depth, i = 1, m.end()
        while depth and i < len(sql):
            depth += {'(': 1, ')': -1}.get(sql[i], 0)
            i += 1
        body = sql[m.end():i - 1]
        for p in split_top(body):
            words = p.split()
            if words:
                defs[(table, words[0].strip('"').lower())] = ' '.join(words[1:])
    for m in re.finditer(r'ALTER TABLE (?:IF EXISTS )?(?:ONLY )?([\w."]+)([^;]*);', sql, flags=re.I):
        table = m.group(1).split('.')[-1].strip('"').lower()
        for action in split_top(m.group(2)):
            a = re.match(r'\s*ADD COLUMN (?:IF NOT EXISTS )?("?\w+"?)\s+(.*)$', action, flags=re.I | re.S)
            if a:
                defs[(table, a.group(1).strip('"').lower())] = ' '.join(a.group(2).split())
                continue
            a = re.match(r'\s*ALTER (?:COLUMN )?("?\w+"?)\s+SET\s+(NOT NULL|DEFAULT\s+.*)$', action, flags=re.I | re.S)
            if a:
                key = (table, a.group(1).strip('"').lower())
                defs[key] = (defs.get(key, '') + ' ' + ' '.join(a.group(2).split())).strip()
    return defs


def split_top(body: str) -> list[str]:
    """Split on commas outside parentheses."""
    parts, d, cur = [], 0, []
    for ch in body:
        d += {'(': 1, ')': -1}.get(ch, 0)
        if ch == ',' and d == 0:
            parts.append(''.join(cur)); cur = []
        else:
            cur.append(ch)
    parts.append(''.join(cur))
    return [p for p in parts if p.strip()]


def fallback(table: str, column: str, defn: str) -> str:
    """What the loader does for a column nothing in Workday returns."""
    if column in DB_SET:
        return DB_SET[column]
    d = re.search(r'\bDEFAULT\s+(.+?)(?:\s+(?:NOT\s+NULL|NULL|CHECK|REFERENCES|PRIMARY|UNIQUE|GENERATED|CONSTRAINT)\b|$)',
                  defn, flags=re.I)
    if d:
        return f'database default ({d.group(1).strip()})'
    if 'GENERATED' in defn.upper():
        return 'computed by the database'
    if re.search(r'\bNOT\s+NULL\b|\bPRIMARY\s+KEY\b', defn, flags=re.I):
        if column.endswith('_id') and 'REFERENCES' in defn.upper():
            return ('manual step: required link with no Workday field found in the KB; confirm its source before go-live '
                    '(the loader matches it on the linked row\'s load key once the source is known)')
        return 'manual step: required and not in Workday; the load review sets it before go-live'
    return 'left null'


def load_fields():
    """op_key -> (op_id, [(field_path, field_name, parent_norm, depth)]) for every SOAP op's response fields."""
    import pyarrow.parquet as pq
    from kb.keys import Resolver
    r = Resolver()
    t = pq.read_table(ROOT / 'data/api_fields.parquet',
                      columns=['op_id', 'direction', 'field_path', 'field_name', 'kind']).to_pylist()
    fields = defaultdict(list)
    op_ids = {}
    for row in t:
        p = row['field_path']
        if row['direction'] != 'response' or not p.startswith('/Response_Data/') or row['kind'] not in ('value', 'reference'):
            continue
        key = r.op_key(row['op_id'])
        op_ids[key] = row['op_id']
        segs = p.strip('/').split('/')
        fields[key].append((p, row['field_name'], norm(segs[-2]) if len(segs) > 1 else '', len(segs)))
    return r, op_ids, fields


def build() -> tuple[list[dict], list[dict]]:
    import pyarrow.parquet as pq
    resolver, soap_ops, fields = load_fields()
    own = [r['table'] for r in csv.DictReader(open(ROOT / 'blueprint/psa/ownership.csv', newline=''))
           if r['status'] == 'psa-owned']
    cross = defaultdict(list)
    for r in csv.DictReader(open(ROOT / 'blueprint/psa/crosswalk.csv', newline='')):
        if r['workday_table_id']:
            cross[r['psa_table']].append((0 if r['relation'] == 'primary' else 1, r['workday_table_id']))
    plan = {r['table_name']: r for r in pq.read_table(ROOT / 'data/extraction_plan.parquet',
                                                       columns=['table_name', 'operation']).to_pylist()}
    defs = column_defs()
    overrides = {(o['table'], o['column']): o for o in csv.DictReader(open(OVERRIDES, newline=''))}
    cols = defaultdict(list)
    for area, _f, table, column in all_columns():
        if area == 'psa' and table in own:
            cols[table].append(column)

    rows, raas_fields = [], defaultdict(set)
    used_overrides, used_raas = set(), set()
    for table in sorted(own):
        wd_tables = [w for _, w in sorted(cross.get(table, []))]
        # Candidate sources in crosswalk order: (workday_table, kind, op_key, op_id)
        sources = []
        for w in wd_tables:
            op = (plan.get(w) or {}).get('operation')
            if op:
                key = next((k for k, n in resolver.ops.items() if n == op), None)
                if key in soap_ops:
                    sources.append((w, 'wws', key, soap_ops[key]))
                elif key:
                    seg, o = key.split('.', 1)
                    service = '_'.join(x.capitalize() for x in seg.split('_'))
                    if op.startswith(seg + '_'):  # a SOAP web service operation the KB has no field list for
                        sources.append((w, 'wws_nofields', key, service + '.' + '_'.join(x.capitalize() for x in o.split('_'))))
                    else:  # a REST resource
                        sources.append((w, 'rest', key, f'{service}.{o}'))
            else:
                sources.append((w, 'data_lake', None, None))
        for column in cols[table]:
            row = dict.fromkeys(MAP_HEADER, '')
            row.update(table=table, column=column)
            if (table, column) in overrides:
                o = overrides[(table, column)]
                row.update({k: o[k] for k in MAP_HEADER if k in o})
                row['rule'] = 'override'
                used_overrides.add((table, column))
            elif f'{table}.{column}' in RAAS_COLUMNS:
                used_raas.add(f'{table}.{column}')
                rep, w, field = RAAS_COLUMNS[f'{table}.{column}']
                row.update(source_type='raas', workday_table=w, raas_report=rep, field_path=field,
                           confidence='medium', inferred='yes', rule='raas')
            elif column in DB_SET or not sources:
                row.update(source_type='none', confidence='high', inferred='no',
                           default_or_step=DB_SET.get(column) or NATIVE_STEP, rule='database' if column in DB_SET else 'native')
            else:
                row.update(match(table, column, sources, fields))
                if row['source_type'] == 'none':
                    row['default_or_step'] = fallback(table, column, defs.get((table, column), ''))
            if row['source_type'] == 'raas':
                raas_fields[row['raas_report']].add(row['field_path'])
            rows.append(row)
    reports = []
    for r in RAAS:
        f = sorted(set(r['extra_fields'].split(';')) | raas_fields.get(r['report'], set()))
        feeds = sorted({x['table'] for x in rows if x['raas_report'] == r['report']})
        reports.append({'report': r['report'], 'area': r['area'], 'data_source': r['data_source'],
                        'workday_table': r['workday_table'], 'prompts': r['prompts'],
                        'feeds_psa_tables': ';'.join(feeds) or '(reconciliation only)',
                        'fields': ';'.join(f), 'why': r['why']})
    UNUSED[:] = [f'overrides.csv: {t}.{c} is not a column of a psa-owned table' for t, c in sorted(set(overrides) - used_overrides)]
    UNUSED.extend(f'RAAS columns in build.py: {k} is not a column of a psa-owned table' for k in sorted(set(RAAS_COLUMNS) - used_raas))
    return rows, reports


UNUSED: list[str] = []  # override rows and report columns that matched no column, filled by build()


_VOCAB: dict[str, str] = {}


def workday_vocabulary() -> dict[str, str]:
    """Every response field name in the KB: normalised name -> the name as Workday spells it."""
    if not _VOCAB:
        import pyarrow.parquet as pq
        for n in sorted(x for x in pq.read_table(ROOT / 'data/api_fields.parquet', columns=['field_name'])
                        .column(0).to_pylist() if x):
            _VOCAB.setdefault(norm(n), n)
    return _VOCAB


def entity_scope(w: str, flds) -> set[str]:
    """The response groups that hold the Workday table's own fields: a group named after it (Customer_Contract_Line_
    Replacement_Data for customer_contract_line), or, when no group is, the top data element of each response object
    (/Response_Data/<Object>/<Object>_Data). Child lists (installments, tasks, attendees, qualifications) are out."""
    own = {parent for _p, _n, parent, _d in flds if parent.startswith(norm(w))
           and re.fullmatch(r'(replacement)?data', parent[len(norm(w)):])}
    if own:
        return own
    return {parent for p, _n, parent, depth in flds if depth == 4 and p.split('/')[3].endswith('_Data')}


def _strip_prefix(n: str, prefixes: list[str]) -> str:
    for p in prefixes:
        if p and n.startswith(p) and len(n) > len(p):
            return n[len(p):]
    return n


def match(table: str, column: str, sources, fields) -> dict:
    base = column[:-3] if column.endswith('_id') else column
    want_exact = norm(column)
    want_ref = norm(base) if column.endswith('_id') else None
    syn = SYNONYMS.get(column, [])
    best = None  # (rank, depth, row)
    for order, (w, kind, key, op_id) in enumerate(sources):
        if kind != 'wws':
            continue
        prefixes = sorted({norm(w), norm(table), norm(w.split('_')[-1])}, key=len, reverse=True)
        flds = fields.get(key, [])
        scope = entity_scope(w, flds)
        for path, name, parent, depth in flds:
            n = norm(name)
            is_ref = n.endswith('reference')
            core = n[:-len('reference')] if is_ref else n
            stripped = _strip_prefix(core, prefixes)
            # The row's own fields only. The primary table may also take a reference to the object it sits in
            # (a contract line's Customer_Contract_Reference); a merged table may not, since that is its own key.
            parent_ref = order == 0 and is_ref and depth == 3
            if parent not in scope and not parent_ref:
                continue
            rank = None
            if order > 0 and not (want_ref and is_ref):
                continue  # a merged table only gives references (x_id = X_Reference), never a generic field
            if (not is_ref and want_exact in (core, stripped)) or (want_ref and is_ref and want_ref in (core, stripped)):
                rank, conf, inf, rule = 0, 'high', 'no', 'exact'
            elif order == 0 and (core in syn or stripped in syn):  # merged tables give exact matches only
                rank, conf, inf, rule = 1, 'medium', 'yes', 'synonym'
            if rank is None:
                continue
            score = (rank, order, depth, path)
            if best is None or score < best[0]:
                best = (score, dict(source_type='wws', workday_table=w, op_id=op_id, field_path=path,
                                    confidence=conf, inferred=inf, rule=rule))
    if best:
        return best[1]
    # No SOAP field: a REST resource, a custom report or the Data Lake for the primary Workday table, but only for
    # a column whose name (or x_id as X_Reference) is a Workday field name somewhere in the KB; anything else is a
    # PSA-only column.
    w, kind, key, op_id = sources[0]
    vocab = workday_vocabulary()
    names = ([want_ref + 'reference'] if want_ref else []) + [norm(column)]
    names += [x for s in syn for x in ((s + 'reference', s) if want_ref else (s, s + 'reference'))]
    guess = next((vocab[k] for k in names if k in vocab), None)
    unmatched = dict(source_type='none', confidence='low', inferred='yes', rule='unmatched',
                     note='no field found in the KB; Workday may still hold it: check before go-live')
    if guess is None:
        return unmatched
    note = 'field named by guess from a KB field name: confirm against a live response'
    if kind == 'wws_nofields':
        return dict(source_type='wws', workday_table=w, op_id=op_id, field_path=guess,
                    confidence='low', inferred='yes', rule='wws_no_field_list', note=note)
    if kind == 'rest':
        return dict(source_type='rest', workday_table=w, op_id=op_id, field_path=guess,
                    confidence='low', inferred='yes', rule='rest', note=note)
    if kind == 'data_lake':
        return dict(source_type='data_lake', workday_table=w, field_path=guess,
                    confidence='low', inferred='yes', rule='lake', note=note)
    return unmatched


def render(rows: list[dict], header: list[str]) -> str:
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=header, lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


RAAS_HEADER = ['report', 'area', 'data_source', 'workday_table', 'prompts', 'feeds_psa_tables', 'fields', 'why']


def problems(rows: list[dict], reports: list[dict], unused: list[str] | None = None) -> list[str]:
    """The PSA-015 acceptance rules, as checks. `unused` defaults to the override rows and report columns the last
    build() call could not place."""
    resolver, _ops, fields = load_fields()
    paths = {(resolver.op_key(op_id), p) for key, lst in fields.items() for op_id in [_ops[key]] for p, *_ in lst}
    out = list(UNUSED if unused is None else unused)
    own = {r['table'] for r in csv.DictReader(open(ROOT / 'blueprint/psa/ownership.csv', newline=''))
           if r['status'] == 'psa-owned'}
    want = {(t, c) for a, _f, t, c in all_columns() if a == 'psa' and t in own}
    seen = defaultdict(int)
    for r in rows:
        seen[(r['table'], r['column'])] += 1
    for k in sorted(want - set(seen)):
        out.append(f'{k[0]}.{k[1]}: no row in source_map.csv')
    for k in sorted(set(seen) - want):
        out.append(f'{k[0]}.{k[1]}: row for a column that is not in a psa-owned table')
    for k, n in seen.items():
        if n > 1:
            out.append(f'{k[0]}.{k[1]}: {n} rows (exactly one expected)')
    names = {r['report'] for r in reports}
    for r in rows:
        where = f"{r['table']}.{r['column']}"
        if r['source_type'] not in SOURCE_TYPES:
            out.append(f"{where}: source_type '{r['source_type']}' is not one of {sorted(SOURCE_TYPES)}")
        if r['confidence'] not in CONFIDENCE:
            out.append(f'{where}: confidence missing')
        if r['inferred'] not in ('yes', 'no'):
            out.append(f'{where}: inferred must be yes or no')
        if r['source_type'] in ('wws', 'rest'):
            if not r['op_id'] or not resolver.resolves('op_id', r['op_id']):
                out.append(f"{where}: op_id '{r['op_id']}' does not resolve in the KB")
        elif r['op_id']:
            out.append(f'{where}: op_id set on a {r["source_type"]} row')
        if r['rule'] in ('exact', 'synonym') and (resolver.op_key(r['op_id']), r['field_path']) not in paths:
            out.append(f"{where}: field {r['field_path']} is not a response field of {r['op_id']}")
        if r['source_type'] == 'raas' and r['raas_report'] not in names:
            out.append(f"{where}: raas_report '{r['raas_report']}' is not in raas_reports.csv")
        if r['source_type'] == 'none' and not r['default_or_step']:
            out.append(f'{where}: no source and no default or manual step')
        if r['source_type'] != 'none' and not r['field_path']:
            out.append(f'{where}: source without a field')
    for area in ('billable transactions', 'invoice proposals', 'utilisation', 'budget vs actual'):
        if not any(r['area'] == area and r['data_source'] and r['fields'] for r in reports):
            out.append(f'raas_reports.csv: no report for {area}')
    return out


def main(argv: list[str]) -> int:
    rows, reports = build()
    text_map, text_raas = render(rows, MAP_HEADER), render(reports, RAAS_HEADER)
    bad = problems(rows, reports)
    if '--check' in argv:
        for path, text in ((MAP_FILE, text_map), (RAAS_FILE, text_raas)):
            if not path.exists() or path.read_text(encoding='utf-8') != text:
                bad.append(f'{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path} is stale: run python3 blueprint/psa/source_map/build.py')
    else:
        MAP_FILE.write_text(text_map, encoding='utf-8')
        RAAS_FILE.write_text(text_raas, encoding='utf-8')
    for b in bad:
        print(b, file=sys.stderr)
    by = defaultdict(int)
    for r in rows:
        by[r['source_type']] += 1
    print(f"{len(rows)} columns: " + ', '.join(f'{k} {by[k]}' for k in sorted(by)) + f'; {len(reports)} reports'
          + (f'; {len(bad)} problems' if bad else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
