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
import pull_notice as notice  # noqa: E402
import pull_plan as plan  # noqa: E402
import test_pull_gate as base  # noqa: E402

HOST, TENANT = base.HOST, base.TENANT


def perms(p):
    return {x for d in p['domains'] for x in d['permissions']}


def test_every_health_pack_gives_a_get_and_view_only_plan():
    packs = plan.load_health()
    assert 'people_data' in packs and 'example' not in packs
    with_domains = 0
    for name in packs:
        try:
            p = plan.build_plan([f'health:{name}'])
        except ValueError as e:      # every check of the pack is outside the map, so nothing can be read
            assert 'none of the chosen checks can be read' in str(e)
            continue
        assert perms(p) <= {'Get', 'View'}, name
        assert p['packs'] == [f'health:{name}']
        assert set(p['checks']) == {c['id'] for c in packs[name]}
        assert all(plan.valid_source(s) for s in p['sources'])
        assert not any(d['domain'].startswith('Self-Service:') for d in p['domains'])
        with_domains += bool(p['domains'])
        plan.assert_read_only(p)
    assert with_domains >= 8


def test_health_checks_add_their_tables_and_query_sources():
    p = plan.build_plan(['health:people_data'])
    assert p['domains'] and 'wql:allActiveEmployees' in p['sources']
    tables = plan.health_tables()
    for hid in p['checks']:
        assert set(tables[hid]) & set(p['tables']) or hid in p.get('not_read', {})


def test_a_check_with_no_catalog_table_adds_no_source_and_is_not_read():
    health = {'x': [{'id': 'HC-X-1', 'sources': ['wql:allActiveEmployees']},
                    {'id': 'HC-X-2', 'sources': ['wql:allLocations']}]}
    p = plan.build_plan(['health:x'], health=health, htables={'HC-X-1': [], 'HC-X-2': ['location']}, ops={})
    assert p['sources'] == ['wql:allLocations'] and p['tables'] == ['location']
    assert list(p['not_read']) == ['HC-X-1']
    text = notice.render(base.issued(), p)
    assert 'no catalog table' not in text and 'HC-X-1' not in text


def test_join_queries_count_as_sources():
    check = {'id': 'HC-X', 'population': {'tool': 'tenant_wql_query', 'args': {'query': 'SELECT a FROM allWorkers'}},
             'join': {'query': {'tool': 'tenant_wql_query', 'args': {'query': 'SELECT b FROM domainSecurityPolicies'}},
                      'on': ['a', 'b']}}
    assert set(plan._query_sources(check)) == {'wql:allWorkers', 'wql:domainSecurityPolicies'}
    hc = {c['id']: c for cs in plan.load_health().values() for c in cs}
    joined = [c for c in json.loads((ROOT / 'health/packs/access_change.json').read_text())['checks'] if 'join' in c]
    for c in joined:
        jq = c['join']['query']
        if jq.get('tool') == 'tenant_wql_query':
            assert {f'wql:{f}' for f in plan.wql_froms(jq['args']['query'])} <= set(hc[c['id']]['sources'])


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
    ({'tool': 'tenant_wql_query', 'args': {'query': "SELECT a FROM allWorkers WHERE n = 'x from payrollResults' -- from y"}},
     ['wql:allWorkers']),
    ({'tool': 'tenant_soap_get', 'args': {'service': 'Integrations', 'operation': 'Get_Business_Process_Delegations'}},
     ['op:Integrations.Get_Business_Process_Delegations']),
    ({'tool': 'tenant_run_report', 'args': {'owner': 'someone', 'report': 'TH_Integration_Messages_RaaS'}},
     ['report:TH_Integration_Messages_RaaS']),
    ({'tool': 'tenant_rest_get', 'args': {'path': '/staffing/v6/workers'}}, ['rest:staffing/v6/workers']),
    ({'tool': 'tenant_rest_get', 'args': {'service': 'staffing', 'version': 'v6', 'resource': 'workers'}},
     ['rest:staffing/v6/workers']),
    (None, []),
]


@pytest.mark.parametrize('q,want', QUERIES)
def test_query_sources(q, want):
    assert plan._query_sources(q) == want


@pytest.mark.parametrize('s', ['op:Human_Resources.Put_Location', 'op:Get_Workers', 'report:My Report', 'report:',
                               'rest:staffing/v6/workers?x=1', 'op:../../x', 'rest:a/../b', 'ftp:x'])
def test_sources_the_gate_cannot_read_stay_out_of_the_plan(s):
    assert not plan.valid_source(s)
    health = {'x': [{'id': 'HC-X-1', 'sources': [s, 'wql:allLocations']}]}
    p = plan.build_plan(['health:x'], health=health, htables={'HC-X-1': ['location']}, ops={})
    assert p['sources'] == ['wql:allLocations'] and p['invalid_sources'] == {'HC-X-1': [s]}


def write_ops(tmp_path, rows):
    f = tmp_path / 'operations.csv'
    f.write_text('op_id,kind,read_only,security_domain,security_domain_hint\n' + ''.join(','.join(r) + '\n' for r in rows))
    return [f]


def test_only_read_operations_give_domains_and_process_domains_come_last(tmp_path):
    ops = plan.op_domains(write_ops(tmp_path, [
        ('Human_Resources.get_workers', 'get', 'True', 'Worker Data: Public Worker Reports', ''),
        ('Expenses.update_expense_entries', 'put', 'False', 'Self-Service: Expense Report', ''),
        ('Supplier.get_invoices', 'get', 'True', 'View: Supplier Invoice Request | Process: Supplier Invoice - Request', ''),
        ('Staffing.get_positions', 'get', 'True', 'Process: Position', 'Process: Position'),
        ('Org.get_orgs', 'get', 'True', '', 'View/Reports: Organization'),
    ]))
    assert ops['human_resources.get_workers'][0] == {'Worker Data: Public Worker Reports'}
    assert ops['expenses.update_expense_entries'][0] == frozenset()
    assert ops['supplier.get_invoices'][0] == {'View: Supplier Invoice Request'}
    assert ops['staffing.get_positions'][0] == {'Process: Position'}   # the only alternative; Get and View only
    assert ops['org.get_orgs'] == (frozenset(), 'View/Reports: Organization')


def test_rows_that_disagree_give_no_domain(tmp_path):
    ops = plan.op_domains(write_ops(tmp_path, [('A.get_x', 'get', 'True', 'Domain One', ''),
                                               ('a.GET_X', 'get', 'True', 'Domain Two', '')]))
    assert ops['a.get_x'][0] == frozenset()


def fake_ops():
    return {'human_resources.get_workers': (frozenset({'Worker Data: Public Worker Reports'}), ''),
            'human_resources.get_organizations': (frozenset(), 'View/Reports: Organization')}


def test_an_op_with_a_kb_domain_adds_that_domain_and_the_rest_are_listed():
    p = plan.build_plan(['Org design'], ops=fake_ops())
    ops = [s for s in p['sources'] if s.startswith('op:')]
    assert 'op:Human_Resources.get_workers' in ops and 'op:Human_Resources.get_organizations' in ops
    assert 'Worker Data: Public Worker Reports' in {d['domain'] for d in p['domains']}
    assert 'op:Human_Resources.get_workers' not in p['source_domain_unknown']
    assert set(ops) - {'op:Human_Resources.get_workers'} <= set(p['source_domain_unknown'])
    assert p['source_domain_hints'] == {'op:Human_Resources.get_organizations': 'View/Reports: Organization'}
    assert perms(p) <= {'Get', 'View'}


def test_the_real_kb_lookup_is_read_only():
    ops = plan.op_domains()
    assert ops and all(k == k.lower() for k in ops)
    assert any(d for d, _ in ops.values()) and any(h for _, h in ops.values())
    assert not any(x.startswith('Self-Service:') or ' | ' in x for d, _ in ops.values() for x in d)


def test_without_kb_domains_every_op_is_unknown():
    p = plan.build_plan(['health:access_change'], ops={})
    assert 'op:Integrations.Get_Business_Process_Delegations' in p['source_domain_unknown']
    assert 'source_domain_hints' not in p


def test_an_assessment_only_plan_keeps_its_old_hash():
    p = plan.build_plan(['Org design'], ops={'x.get_y': (frozenset({'D'}), '')})
    assert 'not_read' not in p and 'invalid_sources' not in p
    old = {k: v for k, v in p.items() if k not in plan.ADVISORY}
    assert p['plan_sha256'] == plan.plan_hash(old)        # the advisory keys do not move the hash


@pytest.mark.parametrize('q', [
    "SELECT workdayID /* ' */ FROM allWorkdayAccounts WHERE n = ' FROM allActiveEmployees '",
    'SELECT workdayID FROM allWorkdayAccounts WHERE n = " FROM allActiveEmployees "',
    "SELECT workdayID FROM allWorkdayAccounts -- FROM allActiveEmployees",
    'SELECT workdayID FROM allActiveEmployees WHERE n = "\\" FROM allWorkdayAccounts',
    'SELECT workdayID FROM "allWorkdayAccounts" WHERE a = 1 AND from allActiveEmployees',
])
def test_the_gate_refuses_a_wql_query_that_hides_its_source(q):
    import urllib.parse
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:people_data']
    g, mock = base.pull(base.issued(cfg))
    t = plan.build_plan(cfg['packs'])['tables'][0]
    with pytest.raises(gate.PullRefused):
        g.read('wql:allActiveEmployees', [t], lambda gg: gg.request(
            'GET', f"https://{HOST}/ccx/api/wql/v1/{TENANT}/data?" + urllib.parse.urlencode({'query': q})))
    for url in (f'https://{HOST}/ccx/api/wql/v1/{TENANT}/dataSources',
                f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data?Query=SELECT+a+FROM+allWorkdayAccounts',
                f'https://{HOST}/ccx/api/wql/v1/{TENANT}/dataSources?query=SELECT+a+FROM+allActiveEmployees',
                f'https://{HOST}/ccx/api/wql/v1/{TENANT}/data?query=SELECT+a+FROM+allActiveEmployees&query='):
        with pytest.raises(gate.PullRefused):
            g.read('wql:allActiveEmployees', [t], lambda gg: gg.request('GET', url))
    g._reading = {'source': 'wql:allActiveEmployees'}
    g.check_request('GET', f"https://{HOST}/ccx/api/wql/v1/{TENANT}/data?" + urllib.parse.urlencode(
        {'query': 'SELECT workdayID FROM allActiveEmployees WHERE hireDate >= "2026-01-01"', 'limit': 100, 'offset': 0}))
    g._reading = None
    assert mock.requests == []


def test_a_rest_source_is_its_exact_path():
    cfg = copy.deepcopy(base.BASE)
    g, _ = base.pull(base.issued(cfg))
    g._reading = {'source': 'rest:staffing/v6/workers'}
    g.check_request('GET', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers')
    with pytest.raises(gate.PullRefused):
        g.check_request('GET', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers/abc/paySlips')
    g._reading = None


def test_the_connector_asks_for_the_report_under_its_source_name():
    sys.path.insert(0, str(ROOT / 'assessment' / 'connector'))
    import connector
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['Reward']
    p = plan.build_plan(cfg['packs'])
    reads = connector.default_reads(cfg, p)
    for r in reads['reads']:
        if r['source'].startswith('wql:'):
            r['query'], r['fields'] = f"SELECT worker FROM {r['source'][4:]}", ['worker']
        if r['source'].startswith('report:'):
            r['owner'], r['report'] = 'ISU_Read', 'Some_Other_Name'
    with pytest.raises(gate.PullRefused) as e:
        connector.check_reads(reads, p)
    assert 'must be named compensation_review_results' in str(e.value.reasons)


def test_the_script_lists_and_prints_health_packs():
    out = subprocess.run([sys.executable, str(GATE / 'pull_plan.py'), '--list-packs'], capture_output=True, text=True,
                         check=True).stdout
    assert 'health:people_data' in out
    out = subprocess.run([sys.executable, str(GATE / 'pull_plan.py'), 'health:people_data', '--json'],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out)['packs'] == ['health:people_data']


@pytest.mark.parametrize('bad', ['ftp:x', 'op:../../x', 'op:Human_Resources.Put_Location', ''])
def test_a_run_file_source_must_be_readable(bad):
    cfg = copy.deepcopy(base.BASE)
    cfg['data_source_domains'] = [{'domain': 'X', 'source': bad}]
    with pytest.raises(gate.PullRefused):
        base.pull(base.issued(cfg))


def test_an_op_source_domain_named_in_the_run_file_is_allowed():
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:access_change']
    src = 'op:Integrations.Get_Business_Process_Delegations'
    assert src in plan.build_plan(cfg['packs'])['sources']
    extra = base.granted_for(cfg) + [{'domain': 'Integration Configure', 'permissions': ['Get', 'View']}]
    assert 'outside the plan' in base.refused(base.issued(cfg), granted=extra)
    cfg['data_source_domains'] = [{'domain': 'Integration Configure', 'source': src}]
    base.pull(base.issued(cfg), granted=extra)


def test_the_notice_names_a_health_pack_plainly():
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:people_data']
    text = notice.render(cfg, plan.build_plan(cfg['packs']))
    assert 'tenant health (people data)' in text and 'health:people_data' not in text


SOAP = ('<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc">'
        '<env:Body><wd:{}_Request/></env:Body></env:Envelope>')


def test_each_request_must_be_the_reads_own_source():
    g, mock = base.pull(base.issued())
    field = ['worker.number_of_direct_reports']
    soap = lambda svc, op: (lambda gg: [gg.request('POST', f'https://{HOST}/ccx/service/{TENANT}/{svc}/v45',
                                                   SOAP.format(op))])
    g.read('op:Human_Resources.get_workers', field, soap('Human_Resources', 'Get_Workers'))
    for fn in (soap('Human_Resources', 'Get_Organizations'), soap('Staffing', 'Get_Workers'),
               lambda gg: gg.request('GET', f'https://{HOST}/ccx/service/customreport2/{TENANT}/o/Any?format=json'),
               lambda gg: gg.request('GET', f'https://{HOST}/ccx/api/staffing/v6/{TENANT}/workers')):
        with pytest.raises(gate.PullRefused):
            g.read('op:Human_Resources.get_workers', field, fn)
    for fn in (soap('Human_Resources', 'Get_Workers'),
               lambda gg: gg.request('GET', f'https://{HOST}/ccx/service/customreport2/{TENANT}/o/Any?format=json')):
        with pytest.raises(gate.PullRefused):
            base.in_read(g, fn)
    assert len(mock.requests) == 1      # only the one matching SOAP call left


def test_a_health_pack_pull_runs_through_the_gate():
    cfg = copy.deepcopy(base.BASE)
    cfg['packs'] = ['health:people_data']
    cfg = base.issued(cfg)
    p = plan.build_plan(cfg['packs'])
    g, mock = base.pull(cfg)
    with g:
        rows = g.read('wql:allActiveEmployees', [p['tables'][0]],
                      lambda gg: gg.request('GET', f"https://{HOST}/ccx/api/wql/v1/{TENANT}/data?query="
                                           'SELECT%20worker%20FROM%20allActiveEmployees')['data'])
        assert rows
        with pytest.raises(gate.PullRefused):
            g.read('wql:allWorkers', [p['tables'][0]], lambda gg: [])


def test_the_assessment_connector_builds_reads_for_a_health_pack():
    sys.path.insert(0, str(ROOT / 'assessment' / 'connector'))
    import connector
    p = plan.build_plan(['health:people_data'])
    covers = connector.source_covers(p)
    assert covers['wql:allActiveEmployees'] and set(covers['wql:allActiveEmployees']) <= set(p['tables'])
    mixed = plan.build_plan(['health:people_data', 'Org design'])
    assert set(connector.source_covers(mixed)) == set(mixed['sources'])
