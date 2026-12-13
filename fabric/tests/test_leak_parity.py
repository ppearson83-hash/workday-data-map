"""FAB-010: persona leak test for the Fabric Workforce model, against the core access model itself.

For one holder of every Workforce role in the synthetic run, and for three targets (themselves, a person inside the
role's Fabric row scope, a person outside it), every sensitivity class is checked two ways:
  - Fabric: what the generated role shows (its row filter through sec_scope, its column classes from out/model.json);
  - core:   what the core database answers for that person, signed in, through explain_access (core_access_chain):
            the same function the core leak suite (blueprint/core/tests/test_access.py) checks against its matrix.
Fabric may never show a class for a target that core denies the person (an extra row or column fails, naming the
persona, role, target and class), and for each role it must show what core grants through that role (nothing goes
missing). The expectation is core's own answer on the same data, not a second hand-kept list.

Needs STAGING_RUN and STAGING_DB (the core fixture database staging/fixture/build.sh loaded, via PGHOST/PGPORT/PGUSER).
"""
import importlib.util
import csv
import json
import re
import os
import subprocess
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('fabric_build_leak', ROOT / 'fabric/build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
spec = importlib.util.spec_from_file_location('core_test_access', ROOT / 'blueprint/core/tests/test_access.py')
core_suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core_suite)

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
DB = os.environ.get('STAGING_DB')
pytestmark = pytest.mark.skipif(RUN is None or not DB, reason='set STAGING_RUN and STAGING_DB')
MODEL = json.loads((ROOT / 'fabric/out/model.json').read_text())
RELS = list(csv.DictReader(open(ROOT / 'fabric/model/relationships.csv')))
AS_OF = MODEL['as_of']
SM = ROOT / 'fabric/workspace/Workforce.SemanticModel/definition'
SCOPES = ('sec_scope', 'sec_scope_month', 'sec_hidden_month')   # per-viewer tables: a viewer's own rows only


def tmdl_hidden(code):
    """(hidden tables, {table: hidden columns}) as the generated role file says, not as build.py meant it."""
    tables, cols, cur = set(), {}, None
    for line in (SM / f'roles/{code}.tmdl').read_text().splitlines():
        if line.startswith('\ttablePermission '):
            cur = re.match(r"\ttablePermission ('[^']+'|\S+)", line).group(1).strip("'")
        elif line.strip() == 'metadataPermission: none' and cur:
            tables.add(cur)
        elif line.startswith('\t\tcolumnPermission ') and line.endswith('= none'):
            cols.setdefault(cur, set()).add(line.split()[1])
    return tables, cols


def visible_classes(code):
    """Every class the role can read in some column of a table it can see, keys included."""
    tables, cols = tmdl_hidden(code)
    seen = {cls for t, tb in MODEL['tables'].items() if t not in SCOPES and t not in tables
            for c, cls in tb['columns'].items() if c not in cols.get(t, set())}
    # a relationship between two visible tables links their rows even through a secured key, so the key's class is
    # readable (worker name next to org name gives the person's org)
    for r in RELS:
        if r['from_table'] not in tables and r['to_table'] not in tables:
            seen.add(MODEL['tables'][r['from_table']]['columns'][r['from_column']])
            seen.add(MODEL['tables'][r['to_table']]['columns'][r['to_column']])
    return seen


MODEL_CLASSES = {cls for t, tb in MODEL['tables'].items() if t not in SCOPES for cls in tb['columns'].values()}


def moving_people():
    """People whose employment, assignment or role assignment changes between the run's as_of and today: core
    judges at today, the run at as_of, so they are left out rather than compared across two dates."""
    return set(psql(f"""select coalesce(string_agg(distinct p, ' '), '') from (
      select e.person_id::text p from employment e where e.hire_date > date '{AS_OF}' and e.hire_date <= current_date
         or e.termination_date >= date '{AS_OF}' and e.termination_date <= current_date
      union select e.person_id::text from assignment a join employment e on e.id = a.employment_id
       where lower(a.valid_during) > date '{AS_OF}' and lower(a.valid_during) <= current_date
          or upper(a.valid_during) > date '{AS_OF}' and upper(a.valid_during) <= current_date
      union select e.person_id::text from role_assignment r join assignment a on a.position_id = r.position_id
       join employment e on e.id = a.employment_id
       where lower(r.valid_during) > date '{AS_OF}' and lower(r.valid_during) <= current_date
          or upper(r.valid_during) > date '{AS_OF}' and upper(r.valid_during) <= current_date) x""").split())


def psql(q):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', DB, '-f', '-'],
                       input=q, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def core_answers(viewer_person, targets):
    """{(target person, class): set of core roles granting it} as core answers for viewer_person, signed in."""
    checks = ', '.join(f"('{t}', '{c}', '{table}.x')" for t in targets for c, (table, _) in core_suite.CLASSES.items())
    out = psql(f"""begin;
update person set auth_user_id = coalesce(auth_user_id, gen_random_uuid()) where id = '{viewer_person}';
select set_config('request.jwt.claims', json_build_object('sub', auth_user_id)::text, true) from person where id = '{viewer_person}';
set local role core_app;
select coalesce(json_agg(json_build_object('t', t, 'c', c, 'a', explain_access(t::uuid, f))), '[]')
from (values {checks}) v(t, c, f);
rollback;""").splitlines()[-1]
    res = {}
    for row in json.loads(out):
        a = row['a']
        res[(row['t'], row['c'])] = {g['role'] for g in a.get('grants') or []} if a.get('allowed') else set()
    return res


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for name, sql in build.gold_specs():
        con.execute(f'create table {name} as {build.render(sql, "duckdb", AS_OF)}')
    return con


def test_fabric_shows_nothing_core_denies_and_misses_nothing_core_grants(gold):
    roles = {r['code']: r for r in MODEL['roles']}
    wrong, checked, positives = [], 0, {}
    moving = sorted(moving_people())
    for code, role in sorted(roles.items()):
        classes = visible_classes(code)
        if role['row_filter'] is None:
            viewers = gold.execute("""select distinct lower(w.work_email) from dim_worker w
                join dim_worker_current c using (employment_id) where w.work_email is not null
                and c.employment_status = 'active' and w.person_id not in (select unnest(?::varchar[])) order by 1 limit 3""",
                                   [moving]).fetchall()
        else:
            text = (SM / f'roles/{code}.tmdl').read_text()
            assert f'sec_scope[role_code] = "{code}"' in text, f'{code}: the role file does not filter by its own scope'
            viewers = gold.execute("""select distinct s.viewer_email from sec_scope s join dim_worker w
                on lower(w.work_email) = s.viewer_email where s.role_code = ? and w.person_id not in (select unnest(?::varchar[]))
                order by 1 limit 3""", [code, moving]).fetchall()
        for (email,) in viewers:
            me = gold.execute('select person_id from dim_worker where lower(work_email) = ? limit 1', [email]).fetchone()[0]
            past = set()
            if role['row_filter'] is None:
                seen = {r[0] for r in gold.execute('select person_id from dim_worker').fetchall()}
            else:
                seen = {r[0] for r in gold.execute("""select w.person_id from sec_scope s join dim_worker w using (employment_id)
                    where s.viewer_email = ? and s.role_code = ?""", [email, code]).fetchall()}
                # FAB-012: past team members and leavers, shown for their months in the viewer's org only. Core has
                # no dated scope and denies them today, so they are not compared with core here: the dated scope has
                # its own test (test_dated_scope.py). They must not be picked as out-of-scope targets either.
                past = {r[0] for r in gold.execute("""select w.person_id from sec_scope_month s join dim_worker w using (employment_id)
                    where s.viewer_email = ? and s.role_code = ?""", [email, code]).fetchall()} - seen
            inside = sorted(seen - {me} - set(moving))[:3]
            outside = [r[0] for r in gold.execute("""select person_id from dim_worker
                where person_id not in (select unnest(?::varchar[])) order by person_id limit 3""",
                [sorted(seen | past | {me} | set(moving))]).fetchall()]
            targets = {'self': me, **{f'in_scope_{i}': t for i, t in enumerate(inside)},
                       **{f'out_of_scope_{i}': t for i, t in enumerate(outside)}}
            core = core_answers(me, set(targets.values()))
            for kind, t in targets.items():
                for cls in core_suite.CLASSES:
                    fabric = t in seen and cls in classes
                    granted = core[(t, cls)]
                    checked += 1
                    case = f'{code} as {email}: {kind} target, class {cls}: fabric={fabric}, core roles={sorted(granted)}'
                    # A Fabric viewer holds one role per model, so Fabric may show only what core grants through that
                    # same role; for the viewer's own record, core's employee_self grant also counts.
                    allowed = code in granted or (kind == 'self' and bool(granted))
                    if fabric and not allowed:
                        wrong.append('EXTRA ' + case)
                    # the model carries only some classes; MISSING is about a class it has but the role cannot read
                    if code in granted and cls in role['classes'] and cls in MODEL_CLASSES and not fabric:
                        wrong.append('MISSING ' + case)
                    positives[code] = positives.get(code, 0) + fabric
    assert not wrong, f'{len(wrong)} of {checked} persona checks differ from core:\n  ' + '\n  '.join(wrong[:20])
    # no vacuous pass: every role that holds a class and has a holder in the run saw something
    for code, role in roles.items():
        if role['viewers_in_run'] != 0 and set(role['classes']) - {'public'}:
            assert positives.get(code), f'{code}: no positive case'
