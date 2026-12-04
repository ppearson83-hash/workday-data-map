"""MAP-016: data/extraction_plan.parquet names a read-only operation per migration table, in foreign-key order."""
import json
import os
import re
import sys

import duckdb
import pandas as pd
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(ROOT, 'pipeline'))
import extraction_plan as xp  # noqa: E402

D = os.path.join(ROOT, 'data')
P = os.path.join(D, 'extraction_plan.parquet')


@pytest.fixture(scope='module')
def con():
    c = duckdb.connect()
    for n in ('extraction_plan', 'apis', 'relationships', 'target_map', 'tables'):
        c.execute(f"create view {n} as select * from read_parquet('{os.path.join(D, n + '.parquet')}')")
    return c


def test_every_operation_is_read_only(con):
    """Acceptance 1: a reviewer's join of the plan to apis.parquet finds no write and no unknown operation."""
    bad = con.execute("""select p.operation from extraction_plan p left join apis a on a.name = p.operation
                         where p.operation is not null and (a.name is null or not a.read_only or a.loader_only)""").fetchall()
    assert bad == []
    assert con.execute("select count(*) from extraction_plan where operation is null and gap is null").fetchall() == [(0,)]


def test_referenced_tables_come_first_or_the_exception_is_listed(con):
    """Acceptance 2: for each non-polymorphic foreign key between plan tables, the operation that returns the referenced
    table is first called before the one that returns the referencing table (or, with no operation, the table's own row
    is earlier), or the referencing row lists the key as an exception with a reason. Two tables one operation returns
    come back in the same call."""
    plan = con.execute("select table_name, step, operation, exceptions from extraction_plan").fetchall()
    first = dict(con.execute("select operation, min(step) from extraction_plan where operation is not null group by 1").fetchall())
    call = {t: first[o] if o else s for t, s, o, _ in plan}
    op = {t: o for t, _, o, _ in plan}
    exc = {t: set(e) for t, _, _, e in plan}
    fks = con.execute("""select from_table, from_column, to_table from relationships
                         where not coalesce(polymorphic, false)""").fetchall()
    checked = 0
    for a, c, b in fks:
        if a in call and b in call:
            checked += 1
            same_call = op[a] is not None and op[a] == op[b] and a != b
            if b == a or (not same_call and call[b] > call[a]):
                assert any(e.startswith(f'{a}.{c} -> {b}: ') and 'second pass' in e for e in exc[a]), (a, c, b)
    assert checked > 100
    called = con.execute("select operation, step from extraction_plan where first_call").fetchall()
    assert {o: s for o, s in called} == first   # first_call marks exactly the first row of each operation
    steps = con.execute("select operation, list(step order by step) from extraction_plan where operation is not null group by 1").fetchall()
    assert all(s == list(range(s[0], s[0] + len(s))) for _, s in steps)   # one operation's tables sit together


def test_the_hr_kb_operations_are_in_the_plan(con):
    """Acceptance 3: HR KB ai-native-design.md section 8 names Get_Workers, Get_Organizations, Get_Positions, Get_Job_Profiles."""
    ops = {o for (o,) in con.execute("select distinct operation from extraction_plan").fetchall()}
    for want in ('_get_workers', '_get_organizations', '_get_positions', '_get_job_profiles'):
        assert any(o and o.endswith(want) for o in ops), want
    got = dict(con.execute("select table_name, operation from extraction_plan").fetchall())
    assert got['worker'] == 'human_resources_get_workers' and got['position'] == 'staffing_get_positions'
    order = dict(con.execute("select operation, min(step) from extraction_plan group by 1").fetchall())
    hr = ['human_resources_get_organizations', 'human_resources_get_job_profiles', 'staffing_get_positions', 'human_resources_get_workers']
    assert [order[o] for o in hr] == sorted(order[o] for o in hr)   # the HR KB's pull order


def test_the_plan_covers_every_catalog_table_the_crosswalks_map_once(con):
    want = {t for (t,) in con.execute("select distinct m.table_name from target_map m join tables t using (table_name)").fetchall()}
    got = con.execute("select table_name, count(*) from extraction_plan group by 1").fetchall()
    assert {t for t, _ in got} == want and all(n == 1 for _, n in got)
    steps = [s for (s,) in con.execute("select step from extraction_plan order by step").fetchall()]
    assert steps == list(range(1, len(steps) + 1))


def test_the_committed_plan_is_what_the_pipeline_builds():
    prefer = json.load(open(xp.PREFER))['tables']
    built = xp.build(*xp.load(D), prefer)
    committed = pd.read_parquet(P)
    assert committed.to_json(orient='records') == built.to_json(orient='records')


def test_a_preferred_operation_that_is_not_read_only_stops_the_build():
    target, apis, links, rel, catalog = xp.load(D)
    with pytest.raises(SystemExit, match='not a read-only operation'):
        xp.build(target, apis, links, rel, catalog, {'worker': {'operation': 'human_resources_put_worker_document', 'source': 'x'}})


def test_a_cycle_is_ordered_and_reported_not_dropped():
    target = pd.DataFrame({'area': ['HR'] * 3, 'table_name': ['a', 'b', 'c']})
    apis = pd.DataFrame({'name': ['get_a'], 'read_only': [True], 'loader_only': [False], 'object': ['a'], 'verb': ['get'],
                         'tables': [['a']], 'segment': ['S']})
    links = pd.DataFrame({'name': ['get_a'], 'table_name': ['a'], 'access': ['read'], 'confidence': ['high'], 'score': [1.0]})
    rel = pd.DataFrame({'from_table': ['a', 'b', 'c', 'c'], 'from_column': ['b_id', 'a_id', 'a_id', 'parent_id'],
                        'to_table': ['b', 'a', 'a', 'c'], 'polymorphic': [False] * 4})
    df = xp.build(target, apis, links, rel, {'a', 'b', 'c'}, {}).set_index('table_name')
    assert df.loc['c', 'step'] == 3 and 'a' in df.loc['c', 'depends_on']
    assert any('cycle' in e for e in list(df.loc['a', 'exceptions']) + list(df.loc['b', 'exceptions']))
    assert any('references its own table' in e for e in df.loc['c', 'exceptions'])
    assert df.loc['b', 'gap'].startswith('no read-only operation')


def test_an_operation_is_called_after_the_operations_its_tables_reference():
    """One call returns every table its operation lands: an early reference table must not pull the call forward."""
    target = pd.DataFrame({'area': ['HR'] * 3, 'table_name': ['org', 'worker', 'worker_type']})
    apis = pd.DataFrame({'name': ['get_orgs', 'get_workers'], 'read_only': [True] * 2, 'loader_only': [False] * 2,
                         'object': ['orgs', 'workers'], 'verb': ['get'] * 2, 'tables': [['org'], ['worker', 'worker_type']],
                         'segment': ['S'] * 2})
    links = pd.DataFrame({'name': ['get_orgs', 'get_workers', 'get_workers'], 'table_name': ['org', 'worker', 'worker_type'],
                          'access': ['read'] * 3, 'confidence': ['high'] * 3, 'score': [1.0] * 3})
    rel = pd.DataFrame({'from_table': ['worker', 'worker'], 'from_column': ['org_id', 'type_id'],
                        'to_table': ['org', 'worker_type'], 'polymorphic': [False] * 2})
    df = xp.build(target, apis, links, rel, {'org', 'worker', 'worker_type'}, {}).set_index('table_name')
    assert df.loc['org', 'step'] == 1 and df.loc['worker_type', 'step'] < df.loc['worker', 'step']
    assert list(df.loc['worker', 'exceptions']) == []


def test_the_plan_builder_cannot_call_a_tenant():
    """Acceptance 4: the item ships no code that connects to Workday."""
    src = open(os.path.join(ROOT, 'pipeline', 'extraction_plan.py')).read()
    assert not re.search(r'\b(requests|urllib|http\.client|socket|httpx|aiohttp|zeep)\b', src)
