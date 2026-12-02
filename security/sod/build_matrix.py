"""SEC-009 first slice: the segregation-of-duties conflict matrix.

For every PSA business process (psa-kb security/bp_security.csv), every HR process (hr-kb business_processes_hr.csv)
and every Finance process (finance-kb security/bp_security.csv), list the groups that can initiate and the groups that
can approve, the groups that can do both (a conflict), and where each fact comes from: catalog, docs, tenant or
inferred. Finance money events point at the assessment checks that already test them (CTL-SEC-01, CTL-SEC-03,
CTL-BP-04a/b in assessment/packs/controls.json); their parameters are read from that file, not restated here.

    python3 security/sod/build_matrix.py [data_dir]
Writes security/sod/conflict_matrix.csv and, when data_dir is given (pipeline/run.sh passes data), the same rows as
data_dir/sod_matrix.parquet for the explorer. Reads only the pinned KB snapshot: no tenant data.
"""
import csv
import json
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, ROOT)
from kb import snapshot  # noqa: E402

OUT = os.path.join(ROOT, 'security', 'sod', 'conflict_matrix.csv')
FIELDS = ['area', 'bp_id', 'bp_name', 'initiating_groups', 'approving_groups', 'both_groups', 'conflict',
          'bp_source', 'initiate_source', 'approve_source', 'money_event', 'assessment_checks', 'note']
NONE = re.compile(r'^(none|n/a|no approval|not documented|none documented)\b', re.I)


def groups(text):
    """Group names from a KB cell: split on | ; and ' or ', drop parenthetical qualifiers and 'none' entries."""
    out = []
    for part in re.split(r'\s*[|;]\s*|\s+or\s+', re.sub(r'\([^)]*\)', '', text or '')):
        g = part.strip(' .,')
        if g and not NONE.match(g) and g.lower() not in {x.lower() for x in out}:
            out.append(g)
    return out


def read(kb, rel):
    with open(snapshot.path(kb, rel), newline='') as f:
        return list(csv.DictReader(f))


def controls():
    with open(os.path.join(ROOT, 'assessment', 'packs', 'controls.json')) as f:
        pack = json.load(f)
    checks = {c['id']: c for c in pack['checks']}
    return checks, set(pack['shared_params']['money_processes'])


def row(area, bp_id, name, init, appr, bp_source, init_source, appr_source, money=False, checks=(), note=''):
    both = [g for g in init if g.lower() in {a.lower() for a in appr}]
    if not init and not appr:
        conflict = 'unknown'
    elif not appr:
        conflict = 'no_approval'
    else:
        conflict = 'yes' if both else 'no'
    return dict(area=area, bp_id=bp_id, bp_name=name, initiating_groups=' | '.join(init), approving_groups=' | '.join(appr),
                both_groups=' | '.join(both), conflict=conflict, bp_source=bp_source,
                initiate_source=init_source if init else '', approve_source=appr_source if appr else '',
                money_event='yes' if money else 'no', assessment_checks=' '.join(checks), note=note)


def psa_rows():
    out = []
    for r in read('psa', 'security/bp_security.csv'):
        # "workday_docs(bp_name); inferred(groups)": the process is documented, its groups are inferred.
        tag = 'inferred' if 'inferred' in r['source'] else 'docs'
        out.append(row('PSA', r['bp_id'], r['bp_name'], groups(r['initiating_groups']), groups(r['approving_groups']),
                       'docs' if 'workday_docs' in r['source'] else 'inferred', tag, tag))
    return out


def hr_rows():
    out = []
    for r in read('hr', 'data/business_processes_hr.csv'):
        tag = 'docs' if r['confidence'] in ('high', 'medium') else 'inferred'
        out.append(row('HR', r['bp_id'], r['bp_name'], groups(r['initiating_security_groups']),
                       groups(r['approval_security_groups']), 'docs', tag, tag, note=f"confidence {r['confidence']}"))
    return out


def finance_rows():
    checks, money = controls()
    sec01 = checks['CTL-SEC-01']['params']
    max_init = checks['CTL-SEC-03']['params']['max_initiators']
    out = []
    for r in read('finance', 'security/bp_security.csv'):
        init, appr = groups(r['initiating_groups']), groups(r['approving_groups'])
        src = r['source']
        bp_source = 'docs' if 'workday_docs' in src else 'tenant'
        if r['in_tenant'] == 'True' and bp_source == 'docs':
            bp_source = 'docs, tenant'
        # FIN-024: approvers named for the process itself are docs; ones derived from a group's description are inferred.
        appr_source = {'process_specific': 'docs', 'group_description': 'inferred'}.get(r['approving_basis'], 'docs')
        is_money = r['bp_id'] in money
        ids = []
        domain = r['bp_policy_domain'] or ''
        if any(re.search(p, domain) for p in sec01['record'] + sec01['pay']):
            ids.append('CTL-SEC-01')
        if len(init) > max_init:
            ids.append('CTL-SEC-03')
        if is_money:
            ids += ['CTL-BP-04a', 'CTL-BP-04b']
        out.append(row('Finance', r['bp_id'], r['bp_name'] or r['bp_id'].replace('_', ' ').title(), init, appr,
                       bp_source, 'docs', appr_source, is_money, ids,
                       '' if init or appr else 'no group names in the KB'))
    return out


def build():
    rows = psa_rows() + hr_rows() + finance_rows()
    return sorted(rows, key=lambda r: (r['area'], r['bp_id']))


def main(data_dir=None):
    rows = build()
    with open(OUT, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    if data_dir:
        import pyarrow as pa
        import pyarrow.parquet as pq
        pq.write_table(pa.Table.from_pylist(rows), os.path.join(data_dir, 'sod_matrix.parquet'))
    n = {a: sum(r['area'] == a for r in rows) for a in ('PSA', 'HR', 'Finance')}
    c = {a: sum(r['area'] == a and r['conflict'] == 'yes' for r in rows) for a in n}
    print(f'sod matrix: {len(rows)} processes {n}, conflicts {c}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
