"""FIN-001 + FIN-002: score the Finance knowledge base and derive its coverage and gap inventory.

Reads only published KB files (kb/snapshot/finance by default), so the outputs hold no tenant data (SEC-003).

    python3 blueprint/finance/kb_quality/build.py [kb_dir] [out_dir]

Writes into <out_dir> (default <kb_dir>/quality):
  finance_coverage.csv          one row per table in data_model/tables.csv plus every object known only from
                                operations or business processes, with a verdict and what would close the gap (FIN-002)
  finance_coverage_summary.csv  counts per subdomain and verdict, with totals
  finance_question_scores.csv   pass or fail for every question in quality/finance_questions.csv, with the file
                                and row that answers each expected item and the known gap a failure falls under (FIN-001)
The same input gives the same bytes.
"""
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

SEP = ' | '
ROOT = Path(__file__).resolve().parents[3]
BLUEPRINT = ROOT / 'blueprint' / 'finance'
VERDICTS = ('catalog-backed', 'API-only', 'inferred', 'missing')
SOURCES = ('catalog', 'api_list', 'workday_docs', 'tenant_read', 'inference')
GROUPS = ('record_to_report', 'procure_to_pay', 'cash_and_bank', 'ar_cash_application', 'budgets', 'payroll_cost', 'indirect_tax')
OUT_OF_SCOPE = re.compile(r'billing|revenue_recogni|\bwip\b|project_margin', re.I)  # psa_owned (FIN-001)

# Objects with no catalog table that the Finance spine needs, with the operations that prove they exist.
# op_ids use the contract form <Service>.<Operation>; Payroll ops are in data/apis.parquet but not in the Finance KB.
API_OBJECTS = {
    'journal_entry': ('gl_accounting', 'Journal Entry', ['Financial_Management.Get_Journals', 'Financial_Management.Submit_Accounting_Journal', 'Financial_Management.Import_Accounting_Journal'],
                      'fin017_capture', 'FIN-017: capture a Get_Journals response to read the journal header fields'),
    'journal_line': ('gl_accounting', 'Journal Line', ['Financial_Management.Get_Journals', 'Financial_Management.Submit_Accounting_Journal'],
                     'fin017_capture', 'FIN-017: capture a Get_Journals response to read journal line and worktag fields'),
    'ledger_balance': ('gl_accounting', 'Ledger Balance', ['Financial_Management.Get_Journals', 'Financial_Management.Get_Beginning_Balance_Journals'],
                       'custom_report', 'Custom report (trial balance by ledger account, period and worktag); no balance operation exists, so balances are derived from journals'),
    'budget': ('budgets', 'Budget (header)', ['Financial_Management.Import_Budget', 'Financial_Management.Import_Budget_Amendment', 'Financial_Management.Get_Budget_Structures'],
               'fin017_capture', 'FIN-017: capture a Get_Budget_Structures response; budget amounts come from Import_Budget requests'),
    'payroll_result': ('payroll_accounting', 'Payroll Result', ['Payroll.Get_Payroll_Results', 'Payroll.Get_Payroll_Balances', 'Payroll.Get_Payroll_Accounting_Options'],
                       'fin017_capture', 'FIN-017: capture a Get_Payroll_Results response to read result and costing lines (Payroll operations added by FIN-027)'),
}


def read(p):
    with open(p, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def split(v):
    return [x.strip() for x in (v or '').split('|') if x.strip()]


def write(p, fields, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


class KB:
    def __init__(self, d):
        self.d = Path(d)
        self.files = {}

    def rows(self, rel):
        if rel not in self.files:
            self.files[rel] = read(self.d / rel)
        return self.files[rel]

    def find(self, rel, pred):
        """First matching row as 'file:line' (line counts the header as line 1), or None."""
        for i, r in enumerate(self.rows(rel), start=2):
            if pred(r):
                return f'{rel}:{i}'
        return None


# ---------------------------------------------------------------- FIN-002 coverage
def ops_by_table(kb):
    ops = defaultdict(set)
    for r in kb.rows('apis/op_table_map.csv'):
        if r['table_id']:
            ops[r['table_id']].add(r['op_id'])
    for r in kb.rows('apis/operations.csv'):
        for t in split(r.get('primary_table_ids')):
            ops[t].add(r['op_id'])
    by_obj = defaultdict(set)
    for r in kb.rows('apis/operations.csv'):
        for o in split(r.get('api_objects')):
            by_obj[o].add(r['op_id'])
    # Name match, for stubs the op -> table map misses: Get_Transaction_Tax_Codes names tax_code.
    by_name = defaultdict(set)
    for r in kb.rows('apis/operations.csv'):
        noun = re.sub(r'^(Get|Put|Submit|Import|Cancel|Update|Delete|Add|Bulk_Import_[A-Za-z]+?)_', '', r['op_id'].split('.', 1)[1]).lower()
        by_name[noun].add(r['op_id'])
    for t in kb.rows('data_model/tables.csv'):
        tid = t['table_id']
        for noun, o in by_name.items():
            if noun in (tid, tid + 's') or noun.endswith('_' + tid + 's') or noun.endswith('_' + tid):
                ops[tid] |= o
    return ops, by_obj


def bps_by_object(kb):
    out = defaultdict(set)
    for r in kb.rows('business_processes/bp_object_map.csv'):
        for k in (r['table_id'], r['object_id']):
            if k:
                out[k].add(r['bp_id'])
    return out


def captured_ops(kb):
    """Operations whose request and response fields FIN-017 recorded in apis/op_fields.csv."""
    return {r['op_id'] for r in kb.rows('apis/op_fields.csv')} if (kb.d / 'apis/op_fields.csv').exists() else set()


def captured(o, cap):
    """Route, close text and whether fields are known, for an object whose operations are o."""
    hit = sorted(x for x in o if x in cap)
    if hit:
        return 'fin017_captured', f'Fields captured from {pick_op(hit)} (FIN-017, apis/op_fields.csv); confirm against a tenant read before relying on them', True
    return None


def pick_op(ops):
    gets = sorted(o for o in ops if '.Get_' in o)
    return (gets or sorted(ops))[0]


def coverage(kb):
    ops, ops_obj = ops_by_table(kb)
    bps = bps_by_object(kb)
    bp_sub = {r['bp_id']: r['subdomain'] for r in kb.rows('business_processes/business_processes.csv')}
    cap = captured_ops(kb)
    rows = []
    for t in kb.rows('data_model/tables.csv'):
        tid, stub = t['table_id'], t['is_stub'] == 'True'
        o, b = sorted(ops[tid] | ops_obj[tid]), sorted(bps[tid])
        if not stub:
            verdict, route, close = 'catalog-backed', 'none', ''
        elif t['scope'] == 'psa_owned':
            verdict, route, close = 'missing', 'design_decision', 'Designed in the PSA KB (scope psa_owned); Finance takes no decision here'
        elif o and captured(o, cap):
            verdict = 'API-only'
            route, close, _ = captured(o, cap)
        elif o:
            verdict, route = 'inferred', 'fin017_capture'
            close = f'FIN-017: capture a {pick_op(o)} response to read the fields of this stub'
        elif b:
            verdict, route = 'inferred', 'custom_report'
            close = f'Custom report on {t["business_object"]} (used by {b[0]}) to list its fields'
        else:
            verdict, route = 'missing', 'design_decision'
            close = 'Design decision: model it as reference data in the blueprint or leave it out (no operation or business process uses it)'
        rows.append(dict(object_id=tid, table_id=tid, business_object=t['business_object'], subdomain=t['subdomain'], scope=t['scope'],
                         in_catalog='True', column_count=t['column_count'], is_stub=t['is_stub'], operations=SEP.join(o),
                         n_operations=len(o), business_processes=SEP.join(b), verdict=verdict, close_gap_route=route,
                         close_gap=close, source='catalog; verdict derived (FIN-002)'))
    tables = {r['object_id'] for r in rows}
    extra = {k for k in bps if k not in tables} | set(API_OBJECTS)
    for oid in sorted(extra):
        if oid in API_OBJECTS:
            sub, name, o, route, close = API_OBJECTS[oid]
            o = sorted(o)
            src = 'public_api_directory; workday_docs; verdict derived (FIN-002)'
        else:
            b = sorted(bps[oid])
            sub = next((bp_sub[x] for x in b if bp_sub.get(x)), '')
            name = oid.replace('_', ' ').title()
            o = sorted(ops_obj[oid])
            route = 'fin017_capture' if o else 'custom_report'
            close = (f'FIN-017: capture a {pick_op(o)} response to read its fields' if o
                     else f'Custom report on {name} (used by {b[0]}) to list its fields; no operation names it')
            src = 'workday_docs (business process objects); verdict derived (FIN-002)'
        verdict = 'API-only' if o else 'inferred'
        if route == 'fin017_capture' and captured(o, cap):
            route, close, _ = captured(o, cap)
        rows.append(dict(object_id=oid, table_id='', business_object=name, subdomain=sub, scope='finance_core', in_catalog='False',
                         column_count='', is_stub='', operations=SEP.join(o), n_operations=len(o),
                         business_processes=SEP.join(sorted(bps.get(oid, ()))), verdict=verdict, close_gap_route=route,
                         close_gap=close, source=src))
    return rows


def summary(rows):
    c = Counter((r['subdomain'] or 'unassigned', r['verdict']) for r in rows)
    subs = sorted({s for s, _ in c})
    out = []
    for s in subs + ['TOTAL']:
        n = {v: (sum(c[(x, v)] for x in subs) if s == 'TOTAL' else c[(s, v)]) for v in VERDICTS}
        out.append(dict(subdomain=s, **{v.replace('-', '_').lower(): n[v] for v in VERDICTS}, total=sum(n.values()), source='inferred (counted from finance_coverage.csv)'))
    return out


# ---------------------------------------------------------------- FIN-001 question scoring
def check(kb, item):
    """Where the KB answers one expected item, or None."""
    kind, _, val = item.partition(':')
    if kind in ('table', 'tablefull'):
        full = kind == 'tablefull'
        return kb.find('data_model/tables.csv', lambda r: r['table_id'] == val and (not full or r['is_stub'] == 'False'))
    if kind == 'column':
        t, c = val.split('.', 1)
        return kb.find('data_model/columns.csv', lambda r: r['table_id'] == t and r['column'] == c)
    if kind == 'op':
        return kb.find('apis/operations.csv', lambda r: r['op_id'] == val)
    if kind == 'fields':  # fields:<op_id>><path suffix>, a request or response field FIN-017 recorded
        op, suffix = val.split('>')
        return kb.find('apis/op_fields.csv', lambda r: r['op_id'] == op and r['field_path'].endswith('/' + suffix))
    if kind == 'bp':
        return kb.find('business_processes/business_processes.csv', lambda r: r['bp_id'] == val)
    if kind == 'link':
        bp, op = val.split('>')
        return kb.find('finance_chain.csv', lambda r: r['bp_id'] == bp and r['op_id'] == op)
    if kind == 'obj':
        bp, o = val.split('>')
        return kb.find('business_processes/bp_object_map.csv', lambda r: r['bp_id'] == bp and o in (r['table_id'], r['object_id']))
    if kind in ('approver', 'initiator'):
        col = 'approving_groups' if kind == 'approver' else 'initiating_groups'
        return kb.find('security/bp_security.csv', lambda r: r['bp_id'] == val and [g for g in split(r.get(col)) if g != 'none documented'])
    if kind == 'blueprint':  # blueprint:<name>, a table, view or function the Finance blueprint defines (a design answer, not Workday)
        return blueprint_object(val)
    if kind == 'default_approver':  # default_approver:<bp_id>, the blueprint default for a process Workday names no approver for (FIN-031)
        return default_approver(kb, val)
    if kind == 'domainof':
        return kb.find('security/table_domain_map.csv', lambda r: r['table_id'] == val)
    if kind == 'rel':
        a, b = val.split('>')
        return kb.find('data_model/relationships.csv', lambda r: r['from_table'] == a and r['to_table'] == b)
    raise ValueError(f'unknown expected item kind: {item}')


def blueprint_object(name):
    """'blueprint/finance/schema.sql#<name>' when the blueprint creates this table, view or function, or None. Named, not
    numbered: a line number would make the scores stale whenever anyone edits the schema above it."""
    rx = re.compile(rf'^create (?:or replace )?(?:table|view|function) {re.escape(name)}\b', re.M)
    return f'blueprint/finance/schema.sql#{name}' if rx.search((BLUEPRINT / 'schema.sql').read_text(encoding='utf-8')) else None


def default_approver(kb, bp):
    """The approval_defaults.csv rule (first match on bp_id) for a process the KB lists with no documented approver,
    as 'blueprint/finance/approval_defaults.csv#<rule_id>', or None when the KB documents one or no rule matches."""
    if not kb.find('business_processes/business_processes.csv', lambda r: r['bp_id'] == bp):
        return None
    if kb.find('security/bp_security.csv', lambda r: r['bp_id'] == bp and [g for g in split(r.get('approving_groups')) if g != 'none documented']):
        return None
    for r in read(BLUEPRINT / 'approval_defaults.csv'):
        if re.search(r['bp_id_pattern'], bp):
            return f"blueprint/finance/approval_defaults.csv#{r['rule_id']}"
    return None


def score(kb, qdir):
    qs = read(qdir / 'finance_questions.csv')
    gaps = read(qdir / 'known_gaps.csv')
    out = []
    for q in qs:
        assert q['process_group'] in GROUPS, q
        assert q['answer_source'] in SOURCES, q
        assert not OUT_OF_SCOPE.search(q['question']), f"{q['q_id']}: psa_owned topic"
        items = split(q['expected'])
        found = [(i, check(kb, i)) for i in items]
        missing = [i for i, w in found if not w]
        gap_ids = sorted({g['gap_id'] for i in missing for g in gaps if re.search(g['matches'], i.split(':', 1)[1] if not g['matches'].startswith('^') else i)})
        if missing and not gap_ids:
            raise SystemExit(f"{q['q_id']}: failed on {missing} but no known gap covers it; add one to known_gaps.csv")
        out.append(dict(q_id=q['q_id'], process_group=q['process_group'], answer_source=q['answer_source'],
                        result='fail' if missing else 'pass', evidence=SEP.join(f'{i} @ {w}' for i, w in found if w),
                        missing=SEP.join(missing), gap_ids=SEP.join(gap_ids), source='inferred (scored against the KB by build.py)'))
    return out


def main(argv):
    kb_dir = Path(argv[0] if argv else 'kb/snapshot/finance')
    out = Path(argv[1]) if len(argv) > 1 else kb_dir / 'quality'
    kb = KB(kb_dir)
    cov = coverage(kb)
    write(out / 'finance_coverage.csv', list(cov[0]), cov)
    summ = summary(cov)
    write(out / 'finance_coverage_summary.csv', list(summ[0]), summ)
    sc = score(kb, kb_dir / 'quality')
    write(out / 'finance_question_scores.csv', list(sc[0]), sc)
    n = Counter(r['result'] for r in sc)
    tags = Counter(r['answer_source'] for r in sc)
    print(f"coverage: {len(cov)} rows, {dict(Counter(r['verdict'] for r in cov))}")
    print(f"questions: {len(sc)}, pass {n['pass']}, fail {n['fail']}; by source {dict(sorted(tags.items()))}")


if __name__ == '__main__':
    main(sys.argv[1:])
