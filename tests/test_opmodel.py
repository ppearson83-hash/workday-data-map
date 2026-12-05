"""Operating model layer (OPM-001): opmodel/operating_model.json stays true to the map and to opmodel/teams.json."""
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
M = json.load(open(os.path.join(ROOT, 'opmodel/operating_model.json')))
CFG = json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))


def test_committed_file_is_fresh():
    r = subprocess.run([sys.executable, 'opmodel/build.py', '--check'], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_group_in_the_map_belongs_to_a_team():
    assert M['unmapped'] == [], f"add these groups to a team in opmodel/teams.json: {M['unmapped']}"


def test_teams_and_tiers_are_consistent():
    tiers = {t['id'] for t in CFG['tiers']}
    ids = [t['id'] for t in CFG['teams']]
    assert len(ids) == len(set(ids))
    for t in CFG['teams']:
        assert t['tier'] in tiers, t['id']
        assert t['function'] in ('HR', 'Finance', 'PSA', 'Cross-functional'), t['id']
    used = {t['tier'] for t in CFG['teams']}
    assert tiers == used, f'tiers with no team: {tiers - used}'
    for k in ('R', 'A', 'C', 'I'):
        for r in M['raci']:
            assert set(r[k]) <= set(ids)
    for p in CFG['sod_pairs']['rules']:
        assert p[1] in CFG['sod_pairs']['duties'] and p[2] in CFG['sod_pairs']['duties'], p


def test_sod_pairs_match_the_core_rules():
    """The toxic pairs shown are the blueprint's own (core migration 0021), not a separate list."""
    sql = open(os.path.join(ROOT, 'blueprint/core/migrations/0021_segregation_of_duties.sql'), encoding='utf-8').read()
    for code, a, b, _ in CFG['sod_pairs']['rules']:
        assert f"('{code}', 'toxic_pair', '{a}', '{b}'" in sql, code


def test_nothing_claims_to_be_tenant_verified():
    """No tenant routing is read here (SEC-003): every link is docs or inferred, and the page says so."""
    assert M['basis']['links_verified_live'] == 0
    assert all(s['source'] in ('docs', 'inferred') for s in M['sod']['same_team'])
    assert 'none is verified against a tenant' in M['basis']['note']


def test_every_sod_conflict_is_on_the_page():
    """Every process the SoD matrix marks conflict=yes in any row shows as started and approved by one group."""
    import duckdb
    want = {r[0] for r in duckdb.sql(f"select distinct bp_id from '{os.path.join(ROOT, 'data/sod_matrix.parquet')}' where conflict = 'yes'").fetchall()}
    got = {s['bp_id'] for s in M['sod']['same_team'] if s['same_group']}
    assert want <= got, f'missing from the page: {sorted(want - got)}'


def test_task_calendar_respects_the_autonomy_policy():
    """OPM-005: a task can be automated only where every process it runs is rule completed, and never under an SoD rule."""
    C = M['calendar']
    assert C['summary']['tasks'] == len(C['tasks']) > 0
    for t in C['tasks']:
        if t['mode'] == 'automate':
            assert all(p['autonomy'] == 'rule_completed' for p in t['processes']), t['id']
            assert 'sod' not in t, t['id']
            if any(p['start_and_approve'] for p in t['processes']):
                assert t.get('sod_note'), f"{t['id']}: one group can start and approve; say who approves instead"

    teams = {t['id'] for t in CFG['teams']}
    assert {t['team'] for t in C['tasks']} <= teams


def test_task_calendar_timings_are_assumptions_not_dates():
    """Every timing is an anchor the page computes from the assumptions, so a company can fit its own calendar."""
    import re
    C = M['calendar']
    keys = {k for k in C['assumptions'] if not k.startswith('_')}
    for t in C['tasks']:
        assert 'key' not in t['at'] or t['at']['key'] in keys, t['id']
        assert not re.search(r'\d{4}-\d{2}-\d{2}', json.dumps(t['at'])), t['id']
    assert C['assumptions']['holidays']['value'] == []


def test_tasks_name_a_role_and_catalogued_security_groups():
    """OPM-006: every task names the business role and the Workday security groups assumed to do it; each group is in
    the map's catalogue and belongs to the task's team, and the page says whether the map links it to the processes."""
    import duckdb
    names = {r[0] for r in duckdb.sql(f"select group_name from '{os.path.join(ROOT, 'data/security_groups.parquet')}'").fetchall()}
    teams = {t['id']: set(t['groups']) for t in json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))['teams']}
    for t in M['calendar']['tasks']:
        assert t['role'] and t['groups'], t['id']
        for g in t['groups']:
            assert g['name'] in names, (t['id'], g['name'])
            assert g['name'] in teams[t['team']], (t['id'], g['name'], 'not a group of the task team')
        assert isinstance(t['manual'], list)


def test_cycles_join_known_tasks_to_the_process_map():
    pm = json.load(open(os.path.join(ROOT, 'data/process_model.json')))
    l1 = {x['id'] for x in pm['l1']}
    ids = {t['id'] for t in M['calendar']['tasks']}
    cycles = M['calendar']['cycles']
    assert cycles
    for c in cycles:
        assert c['tasks'] and set(c['tasks']) <= ids, c['id']
        assert len(set(c['tasks'])) == len(c['tasks']), c['id']
        assert c['value_chain'] is None or c['value_chain'] in l1, c['id']
        assert set(c['sipoc']) == {'suppliers', 'inputs', 'outputs', 'customers'}, c['id']
    assert len({c['id'] for c in cycles}) == len(cycles)
    in_a_cycle = {i for c in cycles for i in c['tasks']}
    assert len(in_a_cycle) >= len(ids) // 2, 'most recurring tasks should sit in an end-to-end cycle'


def test_workday_tasks_are_typed_and_secured_by_catalogued_domains():
    """OPM-007: Workday is tasks as well as business processes. Every Workday item on a task says whether it is a task,
    a set-up task or a report; a domain, when named, is in the map's catalogue; and the calendar has the recurring
    set-up work that runs with no business process, such as each pay group's pay periods."""
    import duckdb
    doms = {r[0] for r in duckdb.sql(f"select distinct domain from '{os.path.join(ROOT, 'data/domains.parquet')}'").fetchall()}
    tasks = M['calendar']['tasks']
    items = [w for t in tasks for w in t['workday']]
    assert all(w['kind'] in ('task', 'setup', 'report') for w in items)
    assert all(w['domain'] in doms for w in items if w.get('domain'))
    setup = [w for w in items if w['kind'] == 'setup']
    assert setup and sum(bool(w.get('domain')) for w in setup) >= 0.75 * len(setup), 'most set-up tasks name their domain'
    ids = {t['id'] for t in tasks}
    assert {'pay_period_schedule', 'complete_pay_period', 'open_next_period', 'currency_rates'} <= ids


def test_lenses_index_every_task_by_group_and_role_and_drill_to_steps():
    """OPM-008: one set of tasks, seen through lenses. Every task appears under each of its security groups and under
    its business role; group lenses list only process steps (L5) in that group's lane; each task's processes carry
    their value chain (L1), process group (L2) and steps so the page can drill down and link to #flows."""
    C = M['calendar']
    groups = {g['slug']: g for g in C['lenses']['groups']}
    roles = {r['slug']: r for r in C['lenses']['roles']}
    for t in C['tasks']:
        assert t['id'] in roles[t['role_slug']]['tasks'], t['id']
        for g in t['groups']:
            assert t['id'] in groups[g['slug']]['tasks'], (t['id'], g['name'])
        for p in t['processes']:
            assert p['l1'] and p['l2'] and p['l1_name'], (t['id'], p['bp_id'])
            assert all(s['mine'] == (s['lane'].lower() in {g['name'].lower() for g in t['groups']}) for s in p['steps'])
    for g in groups.values():
        for s in g['steps']:
            task = next(t for t in C['tasks'] if t['id'] == s['task'])
            step = next(x for p in task['processes'] if p['bp_id'] == s['bp_id'] for x in p['steps'] if x['id'] == s['id'])
            assert step['lane'].lower() == g['name'].lower()
    names = {g['name'] for t in C['tasks'] for g in t['groups']}
    assert {g['name'] for g in C['lenses']['groups']} == names, 'one lens page per group, none merged by a shared address'


def test_personas_hold_catalogued_groups_and_show_their_conflicts():
    """OPM-009: a persona bundles security groups, often across teams. Its tasks are exactly the tasks done through one
    of its groups, and the build names where it would approve its own work."""
    C = M['calendar']
    P = {p['id']: p for p in C['lenses']['personas']}
    assert {'payroll_manager', 'financial_controller', 'small_finance_lead'} <= set(P)
    for p in P.values():
        held = {g['name'] for g in p['groups']}
        assert p['tasks'], p['id']
        assert set(p['tasks']) == {t['id'] for t in C['tasks'] if held & {g['name'] for g in t['groups']}}, p['id']
        assert all(g['team'] for g in p['groups']), p['id']
    assert any(x['task'] == 'payment_proposal' for x in P['small_finance_lead']['conflicts']['approves_own']), \
        'one person proposing and releasing payments must show as a clash'
