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
import json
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
AS_OF = '2026-12-01'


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
    for code, role in sorted(roles.items()):
        if role['row_filter'] is None:
            viewers = gold.execute("""select distinct lower(work_email) from dim_worker where work_email is not null
                and employment_status = 'active' order by 1 limit 1""").fetchall()
        else:
            viewers = gold.execute('select distinct viewer_email from sec_scope where role_code = ? order by 1 limit 1',
                                   [code]).fetchall()
        for (email,) in viewers:
            me = gold.execute('select person_id from dim_worker where lower(work_email) = ? limit 1', [email]).fetchone()[0]
            if role['row_filter'] is None:
                seen = {r[0] for r in gold.execute('select person_id from dim_worker').fetchall()}
            else:
                seen = {r[0] for r in gold.execute("""select w.person_id from sec_scope s join dim_worker w using (employment_id)
                    where s.viewer_email = ? and s.role_code = ?""", [email, code]).fetchall()}
            inside = sorted(seen - {me})[:1]
            outside = gold.execute("""select person_id from dim_worker where person_id not in (select unnest(?::varchar[]))
                order by person_id limit 1""", [sorted(seen | {me})]).fetchall()
            targets = {'self': me, **({'in_scope': inside[0]} if inside else {}),
                       **({'out_of_scope': outside[0][0]} if outside else {})}
            core = core_answers(me, set(targets.values()))
            for kind, t in targets.items():
                for cls in core_suite.CLASSES:
                    fabric = t in seen and cls in role['classes']
                    granted = core[(t, cls)]
                    checked += 1
                    case = f'{code} as {email}: {kind} target, class {cls}: fabric={fabric}, core roles={sorted(granted)}'
                    if fabric and not granted:
                        wrong.append('EXTRA ' + case)            # Fabric shows what core denies the person
                    # what core grants through this very role must be in Fabric too (a role in Fabric is one role)
                    if code in granted and cls in role['classes'] and not fabric:
                        wrong.append('MISSING ' + case)
                    positives[code] = positives.get(code, 0) + fabric
    assert not wrong, f'{len(wrong)} of {checked} persona checks differ from core:\n  ' + '\n  '.join(wrong[:20])
    # no vacuous pass: every role that holds a class and has a holder in the run saw something
    for code, role in roles.items():
        if role['viewers_in_run'] != 0 and set(role['classes']) - {'public'}:
            assert positives.get(code), f'{code}: no positive case'
