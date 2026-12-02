"""SEC-033: the gated pull plan also covers tenant health packs, and op: sources carry their own domain."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / 'security' / 'pull_gate'
sys.path.insert(0, str(GATE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_gate as gate  # noqa: E402
import pull_plan as plan  # noqa: E402
import test_pull_gate as base  # noqa: E402

MODIFY = ('Put', 'Modify', 'Set Up', 'Process')


def perms(p):
    return {x for d in p['domains'] for x in d['permissions']}


def test_every_health_pack_gives_a_get_and_view_only_plan():
    packs = plan.load_health()
    assert 'people_data' in packs and 'example' not in packs
    for name in packs:
        p = plan.build_plan([f'health:{name}'])
        assert perms(p) <= {'Get', 'View'}, name
        assert p['packs'] == [f'health:{name}']
        assert set(p['checks']) == {c['id'] for c in packs[name]}
        plan.assert_read_only(p)


def test_health_checks_add_their_tables_and_query_sources():
    p = plan.build_plan(['health:people_data'])
    assert p['domains'] and 'wql:allActiveEmployees' in p['sources']
    tables = plan.health_tables()
    for hid in p['checks']:
        assert set(tables[hid]) & set(p['tables']) or hid in p['unresolved']


def test_a_single_health_check_can_be_chosen_and_mixed_with_an_assessment_pack():
    one = plan.build_plan(['HC-D-014'])
    assert one['checks'] == ['HC-D-014']
    both = plan.build_plan(['HC-D-014', 'Org design'])
    assert {'HC-D-014', 'ORG-01'} <= set(both['checks'])
    assert set(one['tables']) <= set(both['tables']) | {f.split('.')[0] for f in both['fields']}
    assert set(one['sources']) <= set(both['sources'])


def test_an_unknown_health_pack_is_refused():
    with pytest.raises(ValueError, match='health packs'):
        plan.build_plan(['health:nope'])


QUERIES = [
    ({'tool': 'tenant_wql_query', 'args': {'query': 'SELECT a FROM allWorkers WHERE x IN (SELECT y from jobProfiles)'}},
     ['wql:allWorkers', 'wql:jobProfiles']),
    ({'tool': 'tenant_soap_get', 'args': {'service': 'Integrations', 'operation': 'Get_Business_Process_Delegations'}},
     ['op:Integrations.Get_Business_Process_Delegations']),
    ({'tool': 'tenant_run_report', 'args': {'owner': 'lmcneil', 'report': 'TH_Integration_Messages_RaaS'}},
     ['report:TH_Integration_Messages_RaaS']),
    ({'tool': 'tenant_rest_get', 'args': {'path': '/staffing/v6/workers'}}, ['rest:staffing/v6/workers']),
    (None, []),
]


@pytest.mark.parametrize('q,want', QUERIES)
def test_query_sources(q, want):
    assert plan._query_sources(q) == want


def fake_ops():
    return {'human_resources.get_workers': ('Worker Data: Public Worker Reports', ''),
            'financial_management.get_organizations': ('', 'View/Reports: Organization')}


def test_an_op_with_a_kb_domain_adds_that_domain_and_the_rest_are_listed():
    p = plan.build_plan(['Org design'], ops=fake_ops())
    ops = [s for s in p['sources'] if s.startswith('op:')]
    assert ops, 'the Org design pack reads SOAP operations'
    known = [s for s in ops if s[3:].lower() in fake_ops() and fake_ops()[s[3:].lower()][0]]
    for s in known:
        assert 'Worker Data: Public Worker Reports' in {d['domain'] for d in p['domains']} | set(p['fallback'])
        assert s not in p['source_domain_unknown']
    for s in set(ops) - set(known):
        assert s in p['source_domain_unknown']
    hinted = 'op:Financial_Management.get_organizations'
    if hinted in ops:
        assert p['source_domain_hints'][hinted] == 'View/Reports: Organization'
    assert perms(p) <= {'Get', 'View'}


def test_op_lookup_is_case_insensitive_and_reads_the_real_kb():
    ops = plan.op_domains()
    assert ops and all(k == k.lower() for k in ops)
    assert any(d for d, _ in ops.values()) and any(h for _, h in ops.values())


def test_without_kb_domains_every_op_is_unknown():
    p = plan.build_plan(['health:access_change'], ops={})
    assert 'op:Integrations.Get_Business_Process_Delegations' in p['source_domain_unknown']
    assert p['source_domain_hints'] == {}


def test_the_plan_hash_changes_with_the_op_domains():
    a = plan.build_plan(['Org design'], ops={})
    b = plan.build_plan(['Org design'], ops=fake_ops())
    assert a['plan_sha256'] != b['plan_sha256']


def test_the_script_lists_and_prints_health_packs():
    out = subprocess.run([sys.executable, str(GATE / 'pull_plan.py'), '--list-packs'], capture_output=True, text=True,
                         check=True).stdout
    assert 'health:people_data' in out
    out = subprocess.run([sys.executable, str(GATE / 'pull_plan.py'), 'health:people_data', '--json'],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out)['packs'] == ['health:people_data']


def test_a_run_file_can_name_an_op_source_domain_and_rejects_other_kinds():
    cfg = copy.deepcopy(base.BASE)
    cfg['data_source_domains'] = [{'domain': 'X', 'source': 'op:Human_Resources.Get_Workers'}]
    for bad in ('ftp:x', 'op:../../x y', ''):
        cfg['data_source_domains'] = [{'domain': 'X', 'source': bad}]
        with pytest.raises(gate.PullRefused):
            base.pull(base.issued(cfg))


def test_a_health_pack_pull_runs_through_the_gate():
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:people_data']
    cfg = base.issued(cfg)
    p = plan.build_plan(cfg['packs'])
    g, mock = base.pull(cfg)
    with g:
        rows = g.read('wql:allActiveEmployees', [p['tables'][0]],
                      lambda gg: gg.request('GET', f"https://{base.HOST}/ccx/api/wql/v1/{base.TENANT}/data?query="
                                           'SELECT%20worker%20FROM%20allActiveEmployees')['data'])
        assert rows
        with pytest.raises(gate.PullRefused):
            g.read('wql:allWorkers', [p['tables'][0]], lambda gg: [])


def test_an_op_source_domain_named_in_the_run_file_is_allowed():
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:access_change']
    src = 'op:Integrations.Get_Business_Process_Delegations'
    assert src in plan.build_plan(cfg['packs'])['sources']
    extra = base.granted_for(cfg) + [{'domain': 'Integration Configure', 'permissions': ['Get', 'View']}]
    assert 'outside the plan' in base.refused(base.issued(cfg), granted=extra)
    cfg['data_source_domains'] = [{'domain': 'Integration Configure', 'source': src}]
    base.pull(base.issued(cfg), granted=extra)
