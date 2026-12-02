"""Second build target (INT-018): the same spec and mapping, sourced from the free-to-run blueprint schema
(blueprint/core/migrations plus blueprint/hr/schema.sql) instead of a Workday report.

knowledge/concepts_blueprint.yaml binds each concept to a SQL expression over one worker spine (below), or records
a gap. The build writes out/blueprint/extract.sql (one JSON array, keyed by the same aliases as the Workday report)
and out/blueprint/coverage.json. Rows from extract.sql go through runtime.render unchanged, so every transform,
decision and validation rule is shared with the Workday target."""
import json, os, re, subprocess, yaml

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
ROOT = os.path.dirname(ENGINE)
SCHEMA_FILES = [os.path.join(ROOT, 'blueprint', 'core', 'migrations', f)
                for f in sorted(os.listdir(os.path.join(ROOT, 'blueprint', 'core', 'migrations'))) if f.endswith('.sql')] + \
               [os.path.join(ROOT, 'blueprint', 'hr', 'schema.sql')]

# The worker spine: one row per person, from view worker_current (migration 0006: employment plus today's assignment).
# employment.is_primary defaults to true and a rehire keeps the old row, so a person can hold several primary
# employments; the spine takes the current one (active, on leave or pre-hire first, then the latest hire).
# Joins are added only when a bound expression uses their alias.
SPINE = ("from (select distinct on (w.person_id) w.* from worker_current w where w.is_primary\n"
         "    order by w.person_id, (w.status <> 'terminated') desc, w.hire_date desc nulls last, w.worker_number desc) e\n"
         "  join person p on p.id = e.person_id")
JOINS = {
    'ps': 'left join person_statutory ps on ps.person_id = p.id',
    'pc': 'left join person_contact pc on pc.person_id = p.id',
    'pi_nino': "left join person_identity pi_nino on pi_nino.person_id = p.id and pi_nino.id_type = 'NINO'",
    'jp': 'left join job_profile jp on jp.id = e.job_profile_id',
    'sup': 'left join org_unit sup on sup.id = e.supervisory_org_id',
    'mgr': 'left join employment mgr on mgr.id = e.manager_employment_id',
    'cc': ("left join lateral (select o.* from org_assignment oa join org_unit o on o.id = oa.org_unit_id\n"
           "    where oa.employment_id = e.id and oa.org_type = 'cost_center' and oa.valid_during @> current_date\n"
           "      and upper_inf(oa.recorded_during) order by oa.id limit 1) cc on true"),
}
ORDER = 'order by e.worker_number'


def load_bindings(path=None):
    return (yaml.safe_load(open(path or os.path.join(ENGINE, 'knowledge', 'concepts_blueprint.yaml'))) or {}).get('bindings') or {}


def coverage(mapping, bindings=None):
    """One row per output field: where its value comes from in the blueprint build."""
    bindings = load_bindings() if bindings is None else bindings
    rows = []
    for r in mapping['fields']:
        kind = r['source']['kind']
        row = {'record': r['record'], 'field': r['name'], 'alias': r['alias'], 'concept': r.get('concept'), 'workday_source': kind}
        if kind != 'workday':
            row['blueprint'] = 'same as workday build'        # constant, parameter, blank or aggregate: not sourced
        elif r.get('concept') in bindings and 'expr' in bindings[r['concept']]:
            b = bindings[r['concept']]
            row.update(blueprint='bound', expr=b['expr'], columns=b.get('columns', []), confidence=b.get('confidence'))
        elif r.get('concept') in bindings:
            row.update(blueprint='gap', reason=' '.join(bindings[r['concept']]['gap'].split()))
        else:
            row.update(blueprint='unbound', reason='concept has no blueprint binding yet' if r.get('concept') else 'field has no concept')
        rows.append(row)
    sourced = [x for x in rows if x['workday_source'] == 'workday']
    summary = {k: sum(1 for x in sourced if x['blueprint'] == k) for k in ('bound', 'gap', 'unbound')}
    summary['workday_sourced_fields'] = len(sourced)
    return {'summary': summary, 'fields': rows}


def aliases(expr):
    """Table aliases an expression uses: names before a '.', outside string literals, folded to lower case as
    Postgres folds unquoted identifiers."""
    return {a.lower() for a in re.findall(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\.', re.sub(r"'(?:[^']|'')*'", "''", expr))}


def qident(s):
    return '"' + s.replace('"', '""') + '"'


def extract_sql(mapping, bindings=None):
    """SQL returning one JSON array of objects keyed by report alias, the shape of a Workday RaaS Report_Entry list.
    Gap and unbound fields are left out, so they come through as blank, like an empty Workday field."""
    bindings = load_bindings() if bindings is None else bindings
    cols, seen = [], set()
    for r in coverage(mapping, bindings)['fields']:
        if r['blueprint'] == 'bound' and r['alias'] not in seen:
            seen.add(r['alias'])
            cols.append((r['alias'], r['expr']))
    if not cols:
        return None
    used = set().union(*(aliases(x) for _, x in cols))
    joins = [JOINS[a] for a in JOINS if a in used]
    sel = ',\n    '.join(f"({x})::text as {qident(a)}" for a, x in cols)
    return (f"-- Generated by ie.blueprint (INT-018). Runs against the blueprint schema; returns one JSON array.\n"
            f"select coalesce(json_agg(row_to_json(r)), '[]'::json)\nfrom (\n  select\n    {sel}\n  {SPINE}\n"
            + ''.join(f"  {j}\n" for j in joins) + f"  {ORDER}) r;\n")


def all_bindings_sql(bindings=None):
    """extract_sql over every bound concept, for tests: proves each expression runs against the real schema."""
    bindings = load_bindings() if bindings is None else bindings
    fields = [{'record': 'r', 'name': c, 'alias': c, 'concept': c, 'source': {'kind': 'workday'}}
              for c, b in bindings.items() if 'expr' in b]
    return extract_sql({'fields': fields}, bindings)


def extract(sql, *psql_args):
    """Run extract.sql through psql (PGHOST/PGUSER/... or extra args) and return the entries, nulls dropped."""
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *psql_args, '-c', sql],
                       capture_output=True, text=True, check=True)
    return [{k: v for k, v in e.items() if v is not None} for e in json.loads(r.stdout)]


def schema_columns():
    """{table: set(columns)} parsed from the blueprint schema files (create table and alter table ... add column)."""
    out = {}
    for f in SCHEMA_FILES:
        txt = re.sub(r'--[^\n]*', '', open(f).read())
        for m in re.finditer(r'create table (?:if not exists )?(\w+)\s*\((.*?)\);', txt, re.S | re.I):
            body, depth, part, parts = m.group(2), 0, '', []
            for ch in body:
                depth += ch == '('
                depth -= ch == ')'
                if ch == ',' and depth == 0:
                    parts.append(part)
                    part = ''
                else:
                    part += ch
            parts.append(part)
            cols = out.setdefault(m.group(1).lower(), set())
            for p_ in parts:
                w = p_.split()
                if w and w[0].lower() not in ('primary', 'unique', 'check', 'foreign', 'exclude', 'constraint'):
                    cols.add(w[0].lower())
        for m in re.finditer(r'alter table (\w+) add column (?:if not exists )?(\w+)', txt, re.I):
            out.setdefault(m.group(1).lower(), set()).add(m.group(2).lower())
    return out


def check_bindings(bindings=None):
    """Problems with concepts_blueprint.yaml: unknown table.column, or an entry with neither expr nor gap."""
    bindings = load_bindings() if bindings is None else bindings
    cols, problems = schema_columns(), []
    for concept, b in bindings.items():
        if ('expr' in b) == ('gap' in b):
            problems.append(f'{concept}: needs exactly one of expr or gap')
        for tc in b.get('columns') or []:
            t, _, c = tc.partition('.')
            if c not in cols.get(t, set()):
                problems.append(f'{concept}: {tc} is not in the blueprint schema')
        if 'expr' in b and b.get('confidence') not in ('high', 'medium'):
            problems.append(f'{concept}: confidence must be high or medium')
        for a in sorted(aliases(b.get('expr', ''))):
            if a not in JOINS and a not in ('e', 'p'):
                problems.append(f'{concept}: alias {a} is not on the worker spine')
    return problems
