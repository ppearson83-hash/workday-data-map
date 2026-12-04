"""MAP-012: security crosswalk, data/security_crosswalk.parquet.

    python3 pipeline/security_crosswalk.py data

One row per (knowledge base, Workday security domain) in security/sensitivity/domain_classes.csv (SEC-004): the
domain's sensitivity class in the target schema, the target roles that may read or change that class (role_class_grant
in the shared core migrations, SEC-005), and a proposed policy sentence. Every class is inferred from the knowledge
bases' domain names and sensitivity labels, not read from a tenant, so source is 'inferred' and confidence 'low'.

Domains in data/domains.parquet with no row here are the unmapped domains:
    select distinct domain from dom anti join xwalk using (domain)
"""
import csv
import os
import re
import sys

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CLASSES = os.path.join(ROOT, 'security', 'sensitivity', 'domain_classes.csv')
MIGRATIONS = os.path.join(ROOT, 'blueprint', 'core', 'migrations')
SCHEMAS = [os.path.join(ROOT, 'blueprint', a, 'schema.sql') for a in ('hr', 'finance', 'psa')]
SCOPE_TEXT = {'self': 'own record', 'all': 'everyone'}
# public is not a core class: nothing restricts it, so every signed-in person reads it
PUBLIC_READERS = ['all_staff (everyone)']


def sql_files():
    files = sorted(os.path.join(MIGRATIONS, f) for f in os.listdir(MIGRATIONS) if f.endswith('.sql'))
    return files + [f for f in SCHEMAS if os.path.exists(f)]


def tuples(stmt):
    return [tuple(x.strip().strip("'") for x in t.split(',')) for t in re.findall(r"\(([^()]*)\)", stmt)]


def roles_and_grants():
    """Role definitions (code -> (area, implicit_scope, description)) and grants {(role, class): access}, applied in
    migration order so later updates win."""
    roles, grants = {}, {}
    for f in sql_files():
        text = re.sub(r'--[^\n]*', '', open(f, encoding='utf-8').read())
        for stmt in re.split(r';\s*\n', text):
            s = stmt.strip()
            m = re.match(r'insert into role_definition(\s*\(([^)]*)\))?\s+values\s*(.*)', s, re.S | re.I)
            if m:
                cols = [c.strip() for c in m.group(2).split(',')] if m.group(2) else ['code', 'area', 'implicit_scope', 'description']
                body = re.sub(r'on conflict.*$', '', m.group(3), flags=re.S | re.I)
                for t in re.findall(r"\(((?:'[^']*'|null|[^()'])*)\)", body):
                    vals = [q if n == '' else None for q, n in re.findall(r"'([^']*)'|(null)", t)]
                    row = dict(zip(cols, vals))
                    roles.setdefault(row['code'], (row.get('area'), row.get('implicit_scope'), row.get('description')))
                continue
            m = re.match(r'insert into role_class_grant\s+values\s*(.*)', s, re.S | re.I)
            if m:
                for r, c, a in re.findall(r"\(\s*'([^']+)'\s*,\s*'([^']+)'\s*,\s*'([^']+)'\s*\)", m.group(1)):
                    grants[(r, c)] = a
                continue
            m = re.match(r"update role_class_grant set access = '(\w+)' where role_code = '(\w+)' and class = '(\w+)'", s, re.I)
            if m:
                grants[(m.group(2), m.group(3))] = m.group(1)
    return roles, grants


def label(code, roles):
    scope = roles.get(code, (None, None, None))[1]
    return f"{code} ({SCOPE_TEXT.get(scope, 'as assigned')})"


def main(data):
    roles, grants = roles_and_grants()
    if not grants:
        sys.exit('security_crosswalk: no role_class_grant rows found in the core migrations')
    dom = pd.read_parquet(os.path.join(data, 'domains.parquet'))
    n_tables = dom.groupby('domain').table_name.nunique().to_dict()
    rows = []
    with open(CLASSES, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            cls = r['sensitivity_class']
            if cls == 'public':
                readers, writers = PUBLIC_READERS, []
            else:
                # An aggregate grant (SEC-050) reads totals through rpt_aggregate, never the data: not a reader here.
                readers = sorted(label(ro, roles) for (ro, c), a in grants.items() if c == cls and a != 'aggregate')
                writers = sorted(label(ro, roles) for (ro, c), a in grants.items() if c == cls and a == 'write')
            if not readers:
                sys.exit(f'security_crosswalk: class {cls!r} has no role grant in the core migrations')
            policy = (f"Data in {r['domain']} is class {cls}. Readable by {', '.join(readers)}"
                      + (f"; changeable by {', '.join(writers)}" if writers else '; no role changes it directly')
                      + '. Every other role is denied (deny by default, SEC-005).')
            rows.append(dict(kb=r['kb'], domain=r['domain'], sensitivity_class=cls, target_readers=readers, target_writers=writers,
                             policy=policy, in_catalog=r['domain'] in n_tables, n_tables=int(n_tables.get(r['domain'], 0)),
                             basis=r['basis'], source='inferred', confidence='low'))
    df = pd.DataFrame(rows)
    dup = df[df.duplicated(['kb', 'domain'], keep=False)]
    if len(dup):
        sys.exit(f'security_crosswalk: duplicate (kb, domain): {dup[["kb", "domain"]].values.tolist()[:5]}')
    df.to_parquet(os.path.join(data, 'security_crosswalk.parquet'), index=False)
    unmapped = len(set(dom.domain) - set(df.domain))
    print(f'security_crosswalk: {len(df)} rows, {df.domain.nunique()} domains, {unmapped} catalog domains unmapped, '
          f'{len(roles)} roles, {len(grants)} grants')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data'))
