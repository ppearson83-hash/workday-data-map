"""FAB-001: the generated Fabric items and the gold layer, checked against the synthetic staging run.

Needs STAGING_RUN (CI builds it with staging/fixture/build.sh); the file-only checks run without it.
"""
import csv
import importlib.util
import json
import os
import re
import sys
import types
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    # Unique module names: a bare `import build` would shadow other tests' build modules in the same pytest run.
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = _load('fabric_build', ROOT / 'fabric/build.py')

RUN = Path(os.environ['STAGING_RUN']) if os.environ.get('STAGING_RUN') else None
needs_run = pytest.mark.skipif(RUN is None, reason='set STAGING_RUN to a staging run folder')
WS = ROOT / 'fabric/workspace'
SM = WS / 'Workforce.SemanticModel/definition'
MODEL = json.loads((ROOT / 'fabric/out/model.json').read_text())
SCOPES = ('sec_scope', 'sec_scope_month', 'sec_hidden_month')   # per-viewer tables: own rows only, never class-secured
# The fixture loads the core seed (209 workers, all placed in the core org tree) and the PSA seed, which adds 60
# consultants (PSA-...) to the core tables; only its 5 team leads have an assignment (a position in an org).
CORE_WORKERS, PSA_WORKERS, PSA_PLACED = 209, 60, 5
# The core seed's HR-023 cases (blueprint/core/seed/cases.json) add 25 people with 27 employments: a rehire and a
# person with two concurrent jobs have two each. Three of the 27 have no assignment on the as_of date: the leaver's,
# the rehire's first and the pre-hire's.
CASE_EMPLOYMENTS, CASE_PLACED, CASE_PEOPLE_PLACED = 27, 24, 23
WORKERS = CORE_WORKERS + CASE_EMPLOYMENTS + PSA_WORKERS


@pytest.fixture(scope='module')
def gold():
    con = duckdb.connect()
    build.load_run(con, RUN)
    for name, sql in build.gold_specs():
        con.execute(f'create table {name} as {build.render(sql, "duckdb", "2026-12-01")}')
    return con


@needs_run
def test_outputs_are_up_to_date():
    build.main(['--staging', str(RUN), '--check'])


@needs_run
def test_every_worker_counted_and_headcount_as_of(gold):
    assert gold.execute('select count(*) from dim_worker').fetchone()[0] == WORKERS
    # The Headcount measure's logic, as of the run's as_of date.
    n = gold.execute("""select count(distinct employment_id) from fact_assignment
        where valid_from <= date '2026-12-01' and (valid_to is null or valid_to > date '2026-12-01')""").fetchone()[0]
    # It counts employments: the person with two concurrent jobs is in it twice.
    assert n == CORE_WORKERS + CASE_PLACED + PSA_PLACED
    people = gold.execute("""select count(distinct w.person_id) from fact_assignment a join dim_worker w using (employment_id)
        where a.valid_from <= date '2026-12-01' and (a.valid_to is null or a.valid_to > date '2026-12-01')""").fetchone()[0]
    assert people == CORE_WORKERS + CASE_PEOPLE_PLACED + PSA_PLACED
    assert gold.execute('select count(*) from dim_worker_current where date_of_birth is null').fetchone()[0] == 0


@needs_run
def test_row_security_mirrors_the_core_model(gold):
    def seen(email, role):
        return gold.execute('select count(*) from sec_scope where viewer_email = ? and role_code = ?', [email, role]).fetchone()[0]
    # Everyone sees exactly their own employments as employee_self: one each, except the two HR-023 case people who
    # have two (the rehire and the person with two concurrent jobs).
    assert gold.execute("""select viewer_email, count(*) from sec_scope where role_code = 'employee_self'
        group by viewer_email having count(*) <> 1 order by 1""").fetchall() == [
        ('person221@demo.invalid', 2), ('person222@demo.invalid', 2)]
    # HR admin and payroll (scope all) see everyone.
    assert seen('person2@demo.invalid', 'hr_admin') == WORKERS
    assert seen('person4@demo.invalid', 'payroll_admin') == WORKERS
    # The top org's manager sees the whole tree below; a manager never gains anyone outside their subtree.
    top = gold.execute("""select lower(p.work_email) from dim_org_unit o join core_assignment a on a.position_id = o.manager_position_id
        join core_employment e on e.id = a.employment_id join core_person p on p.id = e.person_id
        where o.org_type = 'supervisory' and o.parent_org_unit_id is null""").fetchone()[0]
    # every core employment with an assignment on the as_of date; the PSA leads sit in the practice's own tree
    assert seen(top, 'manager') == CORE_WORKERS + CASE_PLACED
    outside = gold.execute("""select count(*) from sec_scope s
        join core_role_assignment r on r.role_code = 'manager'
        join core_assignment ha on ha.position_id = r.position_id and ha.valid_during_to is null
        join core_employment he on he.id = ha.employment_id join core_person hp on hp.id = he.person_id
             and lower(hp.work_email) = s.viewer_email
        join dim_worker_current w on w.employment_id = s.employment_id
        where s.role_code = 'manager' and not exists (select 1 from core_role_assignment r2
            join core_assignment ha2 on ha2.position_id = r2.position_id and ha2.employment_id = he.id
            join core_org_closure k on k.ancestor_id = r2.org_unit_id and k.descendant_id = w.supervisory_org_id
            where r2.role_code = 'manager')""").fetchone()[0]
    assert outside == 0
    # Nobody without a role assignment appears under a non-implicit role.
    assert gold.execute("select count(*) from sec_scope where role_code = 'project_manager'").fetchone()[0] == 0


def roles():
    return {r['code']: r for r in MODEL['roles']}


def test_column_security_follows_class_grants():
    r = roles()
    assert 'date_of_birth' in r['manager']['hidden_columns']['dim_worker_current']
    assert 'leave_reason' in r['manager']['hidden_columns']['fact_leave_request']
    assert 'leave_reason' in r['hr_partner']['hidden_columns']['fact_leave_request']
    assert r['hr_admin']['hidden_columns'] == {} and r['hr_admin']['hidden_tables'] == []
    # a role with no class of person data sees no worker table at all (FAB-012: dim_worker is no longer mid-chain)
    assert {'dim_worker', 'dim_worker_current'} <= set(r['security_admin']['hidden_tables'])
    assert {'fact_assignment', 'fact_leave_request', 'fact_worker_event', 'dim_worker_current'} <= set(r['all_staff']['hidden_tables'])
    for code, role in r.items():
        for t, cols in role['hidden_columns'].items():
            for c in cols:
                assert MODEL['tables'][t]['columns'][c] not in role['classes'], (code, t, c)
        for t, tb in MODEL['tables'].items():
            if t in role['hidden_tables'] or t in SCOPES:
                continue
            for c, cls in tb['columns'].items():
                if cls not in role['classes']:   # keys included (FAB-010)
                    assert c in role['hidden_columns'].get(t, []), f'{code} can see {t}.{c} ({cls})'


def test_every_role_file_filters_rows_or_is_directory_only():
    for code, role in roles().items():
        text = (SM / f'roles/{code}.tmdl').read_text()
        for t in SCOPES:
            assert f'tablePermission {t} = [viewer_email] = LOWER ( USERPRINCIPALNAME () ) && [role_code] = "{code}"' in text
        if role['row_filter']:
            assert f'sec_scope[role_code] = "{code}"' in text
        else:
            assert code == 'all_staff' or {'dim_worker', 'dim_worker_current', 'fact_assignment', 'fact_leave_request',
                                           'fact_worker_event'} <= set(role['hidden_tables']), code


def test_tmdl_references_resolve():
    tables = {p.stem: p.read_text() for p in (SM / 'tables').glob('*.tmdl')}
    assert set(tables) == set(MODEL['tables'])
    model = (SM / 'model.tmdl').read_text()
    for t in tables:
        assert f'ref table {t}' in model
        assert f'entityName: {t}' in tables[t]
    for m in re.finditer(r'(fromColumn|toColumn): (\w+)\.(\w+)', (SM / 'relationships.tmdl').read_text()):
        assert f'\tcolumn {m.group(3)}\n' in tables[m.group(2)], m.group(0)
    for f in SM.rglob('*.tmdl'):
        for line in f.read_text().splitlines():
            assert not line.startswith(' '), f'{f.name}: TMDL indents with tabs'


def test_notebook_carries_the_gold_sql_for_spark():
    nb = (WS / 'LoadStaging.Notebook/notebook-content.py').read_text()
    assert nb.startswith('# Fabric notebook source')
    assert '{{date_add' not in nb and 'date_add(date' in nb
    assert '{{as_of}}' in nb and 'sql.replace("{{as_of}}"' in nb
    for m in build.MODELS:
        for name, _ in build.gold_specs(ROOT / 'fabric' / m['gold']):
            assert f"('{name}'," in nb
    compile(nb, 'notebook-content.py', 'exec')


def test_platform_files_and_placeholders():
    for p in WS.glob('*/.platform'):
        meta = json.loads(p.read_text())
        assert p.parent.name == f"{meta['metadata']['displayName']}.{meta['metadata']['type']}"
    param = (WS / 'parameter.yml').read_text()
    for ph in (build.WS_PLACEHOLDER, build.LH_PLACEHOLDER):
        assert ph in param


def test_no_tenant_data_in_outputs():
    text = '\n'.join(p.read_text() for p in WS.rglob('*') if p.is_file()) + (ROOT / 'fabric/out/model.json').read_text()
    assert 'myworkday.com' not in text and '@' not in text.replace('@demo.invalid', '')


def test_no_role_hides_a_chain_table_or_filters_a_hidden_table():
    """Power BI refuses table security that breaks a relationship chain; a secured column in a relationship is fine."""
    import csv
    rels = list(csv.DictReader((ROOT / 'fabric/model/relationships.csv').open()))
    chain = {r['from_table'] for r in rels} & {r['to_table'] for r in rels}
    assert not chain   # FAB-012: every fact and dim_worker_current points straight at its dimensions
    for code, role in roles().items():
        assert not chain & set(role['hidden_tables']), code
        text = (SM / f'roles/{code}.tmdl').read_text()
        for t in role['hidden_tables']:
            assert f'tablePermission {t} =' not in text, (code, t)


def test_deploy_refuses_anything_but_synthetic(tmp_path):
    deploy = _load('fabric_deploy', ROOT / 'fabric/deploy.py')
    def run(manifest):
        (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
        with pytest.raises(SystemExit) as e:
            deploy.main(['--staging', str(tmp_path)])
        return str(e.value)
    assert 'refusing' in run({'run_id': 'x', 'schemas': {}})
    assert 'refusing' in run({'run_id': 'x', 'schemas': {'core': {'source': 'synthetic:a', 'tables': {
        'person': {'source': 'workday:capture/1'}}}}})
    assert 'missing environment' in run({'run_id': 'x', 'schemas': {'core': {'source': 'synthetic:a', 'tables': {
        'person': {'source': 'synthetic:a'}}}}})


def test_lakehouse_is_default_deny():
    # FAB-008 / SEC-041: no OneLake data access role, so no Viewer reads bronze, silver or gold directly.
    assert json.loads((ROOT / 'fabric/out/onelake_roles.json').read_text()) == {'value': []}


# Behaviour of the deploy security checks against a fake Fabric API (FAB-008 review M1-M5).
deploy = _load('fabric_deploy_sec', ROOT / 'fabric/deploy.py')
F_WS, F_LH, F_SP, F_ADMIN, F_OTHER = ('11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222',
                            '33333333-3333-3333-3333-333333333333', '44444444-4444-4444-4444-444444444444',
                            '55555555-5555-5555-5555-555555555555')


class FakeResp:
    def __init__(self, status, body):
        self.status_code, self._body, self.headers, self.text = status, body, {}, json.dumps(body)

    def json(self):
        return self._body


class FakeApi(deploy.Api):
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def call(self, method, url, scope=None, ok=(200, 201, 202), **kw):
        self.calls.append((method, url))
        key = (method, url) if (method, url) in self.routes else (method, url.split('?')[0])
        status, body = self.routes[key]
        return deploy.check_status(method, url, FakeResp(status, body), ok)


ROLES = f'{deploy.FABRIC}/workspaces/{F_WS}/roleAssignments'
DAR = f'{deploy.FABRIC}/workspaces/{F_WS}/items/{F_LH}/dataAccessRoles'


def assignment(pid, role, kind='User'):
    return {'principal': {'id': pid, 'type': kind}, 'role': role}


def run_roles(body, capsys, status=200):
    api = FakeApi({('GET', ROLES): (status, body)})
    try:
        deploy.check_workspace_roles(api, F_WS, {F_ADMIN}, F_SP)
        err = None
    except SystemExit as e:
        err = str(e)
    out = capsys.readouterr().out + (err or '')
    for gid in (F_WS, F_LH, F_SP, F_ADMIN, F_OTHER):
        assert gid not in out, 'an id reached the log'
    return err


def test_roles_pass_with_only_the_app_and_named_admin(capsys):
    assert run_roles({'value': [assignment(F_SP, 'Member', 'ServicePrincipal'), assignment(F_ADMIN, 'Admin')]}, capsys) is None


@pytest.mark.parametrize('body, needle', [
    ({'value': []}, 'empty'),
    ({}, 'without a value list'),
    ({'value': 'x'}, 'without a value list'),
    ({'value': [assignment(F_ADMIN, 'Admin')]}, 'service principal is not in the list'),
    ({'value': [assignment(F_SP, 'Member'), assignment(F_OTHER, 'Viewer')]}, 'Viewer'),
    ({'value': [assignment(F_SP, 'Member'), assignment(F_OTHER, 'Contributor', 'Group')]}, 'group'),
    ({'value': [assignment(F_SP, 'Member'), assignment(F_OTHER, 'Admin')]}, 'outside FABRIC_ADMIN_OBJECT_IDS'),
])
def test_roles_fail_closed(body, needle, capsys):
    err = run_roles(body, capsys)
    assert err and needle in err


def test_roles_read_every_page(capsys):
    page2 = f'{ROLES}?continuationToken=abc'
    api = FakeApi({('GET', ROLES): (200, {'value': [assignment(F_SP, 'Member')], 'continuationUri': page2}),
                   ('GET', page2): (200, {'value': [assignment(F_OTHER, 'Admin')]})})
    with pytest.raises(SystemExit, match='outside FABRIC_ADMIN_OBJECT_IDS'):
        deploy.check_workspace_roles(api, F_WS, {F_ADMIN}, F_SP)


def test_roles_refuse_a_non_200(capsys):
    assert '202' in run_roles({'value': [assignment(F_SP, 'Member')]}, capsys, status=202)


@pytest.mark.parametrize('put, got, needle', [
    ((403, {'errorCode': 'InsufficientPrivileges'}), (200, {'value': []}), 'Admin or Member'),
    ((404, {}), (200, {'value': []}), 'refused'),
    ((200, {}), (200, {'value': [{'name': 'DefaultReader', 'decisionRules': [], 'members': {}}]}), 'drifted'),
    ((200, {}), (200, {}), 'without a value list'),
])
def test_lock_fails_closed(put, got, needle, capsys):
    api = FakeApi({('PUT', DAR): put, ('GET', DAR): got})
    with pytest.raises(SystemExit) as e:
        deploy.lock_lakehouse(api, F_WS, F_LH)
    assert needle in str(e.value)
    out = capsys.readouterr().out + str(e.value)
    assert F_WS not in out and F_LH not in out


def test_lock_passes_when_the_set_matches(capsys):
    api = FakeApi({('PUT', DAR): (200, {}), ('GET', DAR): (200, {'value': []})})
    deploy.lock_lakehouse(api, F_WS, F_LH)
    assert ('PUT', DAR) in api.calls


def test_errors_never_print_ids():
    assert deploy.what(f'{deploy.FABRIC}/workspaces/{F_WS}/items/{F_LH}/jobs?x={F_WS}') == '/workspaces/<id>/items/<id>/jobs'
    assert F_WS not in deploy.error_code(FakeResp(400, {'errorCode': f'Bad {F_WS}'}))


def test_deploy_order_locks_before_loading(tmp_path, monkeypatch):
    """Drive main() with every step faked and check the real call order (M5, replaces a source-text check)."""
    (tmp_path / 'manifest.json').write_text(json.dumps({'run_id': 'r1', 'schemas': {'core': {
        'source': 'synthetic:a', 'tables': {'person': {'source': 'synthetic:a'}}}}}))
    for k, v in {'FABRIC_TENANT_ID': 't', 'FABRIC_CLIENT_ID': 'c', 'FABRIC_CLIENT_SECRET': 's',
                 'FABRIC_WORKSPACE_ID': F_WS, 'FABRIC_ADMIN_OBJECT_IDS': F_ADMIN}.items():
        monkeypatch.setenv(k, v)
    azure = types.ModuleType('azure'); ident = types.ModuleType('azure.identity')
    ident.ClientSecretCredential = lambda *a: object()
    monkeypatch.setitem(sys.modules, 'azure', azure); monkeypatch.setitem(sys.modules, 'azure.identity', ident)
    calls = []

    def rec(name, ret=None):
        def f(*a, **kw):
            calls.append(name + ('(verify)' if kw.get('apply') is False else ''))
            return ret
        return f
    for name in ('preflight', 'mask_all_items', 'upload', 'run_notebook', 'refresh_model', 'lock_lakehouse',
                 'check_model_shares', 'check_item_access', 'redact_logging'):
        monkeypatch.setattr(deploy, name, rec(name))
    monkeypatch.setattr(deploy, 'check_workspace_roles', rec('roles', {F_SP}))
    monkeypatch.setattr(deploy, 'publish', lambda cred, ws, kinds, repo=None: calls.append('publish:' + '+'.join(kinds)))
    monkeypatch.setattr(deploy, 'item_id', lambda *a: F_LH)
    monkeypatch.setattr(deploy, 'token_oid', lambda cred: F_SP)
    monkeypatch.setattr(deploy, 'Api', lambda cred: None)
    monkeypatch.setattr(deploy, 'get_all', lambda api, url: [{'id': F_LH}, {'id': F_OTHER}])
    deploy.main(['--staging', str(tmp_path)])
    calls = [c for c in calls if c != 'redact_logging']
    assert calls == ([
        'preflight', 'mask_all_items', 'roles', 'publish:Lakehouse+Notebook', 'mask_all_items',
        'lock_lakehouse', 'roles', 'upload', 'run_notebook', 'publish:SemanticModel+Report']
        + ['refresh_model'] * len(deploy.MODELS) + [
        'lock_lakehouse(verify)', 'roles', 'check_item_access', 'check_model_shares', 'check_model_shares'])
    assert set(deploy.MODELS) == {m['name'] for m in build.MODELS}


def test_app_must_be_exactly_member(capsys):
    err = run_roles({'value': [assignment(F_SP, 'Admin', 'ServicePrincipal'), assignment(F_ADMIN, 'Admin')]}, capsys)
    assert err and 'exactly Member' in err


def test_admin_allow_list_parsing():
    assert deploy.parse_admins(f' {F_ADMIN.upper()} ,{F_OTHER}') == {F_ADMIN, F_OTHER}
    for bad in ('', ' , ', 'someone@example.com', f'{F_ADMIN},nope'):
        with pytest.raises(SystemExit) as e:
            deploy.parse_admins(bad)
        assert 'example.com' not in str(e.value)


def test_continuation_must_stay_on_the_fabric_api():
    api = FakeApi({('GET', ROLES): (200, {'value': [], 'continuationUri': 'https://evil.example/next'})})
    with pytest.raises(SystemExit, match='outside the Fabric API'):
        deploy.get_all(api, ROLES)


def test_library_logs_are_redacted(capsys):
    import logging
    before = logging.getLogRecordFactory()
    deploy.redact_logging()
    log = logging.getLogger('fabric_cicd.test')
    log.propagate = False
    h = logging.StreamHandler(sys.stdout)
    log.addHandler(h)
    try:
        log.error('GET https://api.fabric.microsoft.com/v1/workspaces/%s/items/%s failed', F_WS, F_LH)
    finally:
        log.removeHandler(h)
        logging.setLogRecordFactory(before)
        logging._fabric_redacting = False
    out = capsys.readouterr().out
    assert F_WS not in out and F_LH not in out and '<id>' in out


def test_publish_errors_are_redacted(monkeypatch):
    import types
    fake = types.ModuleType('fabric_cicd')

    class Boom(Exception):
        pass

    def fail(*a, **k):
        raise Boom(f'POST /v1/workspaces/{F_WS}/items/{F_LH} -> 400')
    fake.FabricWorkspace, fake.publish_all_items = fail, fail
    monkeypatch.setitem(sys.modules, 'fabric_cicd', fake)
    import logging
    monkeypatch.setattr(logging, '_fabric_redacting', True, raising=False)  # leave the global log factory alone
    with pytest.raises(SystemExit) as e:
        deploy.publish(None, F_WS, ['Lakehouse'])
    assert F_WS not in str(e.value) and F_LH not in str(e.value) and '<id>' in str(e.value)


def test_log_tracebacks_are_redacted(capsys):
    import logging
    before = logging.getLogRecordFactory()
    deploy.redact_logging()
    log = logging.getLogger('fabric_cicd.tb')
    h = logging.StreamHandler(sys.stdout)
    log.addHandler(h)
    try:
        try:
            raise RuntimeError(f'GET https://api.fabric.microsoft.com/v1/workspaces/{F_WS}/items failed')
        except RuntimeError:
            log.error('boom', exc_info=True, stack_info=True)
    finally:
        log.removeHandler(h)
        logging.setLogRecordFactory(before)
        logging._fabric_redacting = False
    out = capsys.readouterr().out
    assert 'RuntimeError' in out and F_WS not in out and '<id>' in out


def test_uncaught_errors_exit_redacted(monkeypatch):
    def boom(argv=None):
        raise ConnectionError(f'https://api.fabric.microsoft.com/v1/workspaces/{F_WS}/items timed out')
    monkeypatch.setattr(deploy, 'main', boom)
    with pytest.raises(SystemExit) as e:
        deploy.run([])
    assert F_WS not in str(e.value.code) and 'ConnectionError' in str(e.value.code)


MODEL_USERS = f'{deploy.POWERBI}/groups/{F_WS}/datasets/{F_LH}/users'


@pytest.mark.parametrize('users, needle', [
    ([], None),
    ([{'identifier': 'admin@example.test', 'principalType': 'User', 'datasetUserAccessRight': 'ReadWriteReshareExplore'},
      {'identifier': F_SP, 'principalType': 'App', 'datasetUserAccessRight': 'ReadWriteReshareExplore'}], None),
    ([{'identifier': 'someone@example.test', 'principalType': 'User', 'datasetUserAccessRight': 'Read'}], 'without a checked'),
    ([{'identifier': F_OTHER, 'principalType': 'Group', 'datasetUserAccessRight': 'Read'}], 'group'),
    ([{'principalType': 'User', 'datasetUserAccessRight': 'Read'}], 'without a checked'),
])
def test_model_shares(users, needle, capsys):
    api = FakeApi({('GET', MODEL_USERS): (200, {'value': users})})
    try:
        deploy.check_model_shares(api, F_WS, F_LH, {'admin@example.test', F_SP})
        err = None
    except SystemExit as e:
        err = str(e)
    out = capsys.readouterr().out + (err or '')
    assert (err is None) if needle is None else (needle in err)
    for x in ('someone@example.test', F_OTHER, F_SP):
        assert x not in out


@pytest.mark.parametrize('status, body', [(403, {'error': {'code': 'Unauthorized'}}), (200, {'nope': 1})])
def test_model_shares_fail_closed(status, body):
    api = FakeApi({('GET', MODEL_USERS): (status, body)})
    with pytest.raises(SystemExit):
        deploy.check_model_shares(api, F_WS, F_LH, {F_SP})


def test_role_check_returns_the_names_the_model_api_uses(capsys):
    body = {'value': [
        {'principal': {'id': F_SP, 'type': 'ServicePrincipal', 'servicePrincipalDetails': {'aadAppId': F_OTHER}}, 'role': 'Member'},
        {'principal': {'id': F_ADMIN, 'type': 'User', 'userDetails': {'userPrincipalName': 'Admin@Example.test'}}, 'role': 'Admin'}]}
    names = deploy.check_workspace_roles(FakeApi({('GET', ROLES): (200, body)}), F_WS, {F_ADMIN}, F_SP)
    assert {'admin@example.test', F_OTHER, F_SP, F_ADMIN} <= names


ITEMS = f'{deploy.FABRIC}/workspaces/{F_WS}/items'
F_READER = '66666666-6666-6666-6666-666666666666'


def grant(pid, perms, kind='User', extra=()):
    return {'principal': {'id': pid, 'type': kind}, 'itemAccessDetails': {'permissions': list(perms), 'additionalPermissions': list(extra)}}


def run_items(users, item_type='Lakehouse', status=200, reader=F_READER):
    api = FakeApi({('GET', ITEMS): (200, {'value': [{'id': F_LH, 'type': item_type}]}),
                   ('GET', f'{deploy.FABRIC}/admin/workspaces/{F_WS}/items/{F_LH}/users'): (status, {'accessDetails': users})})
    try:
        deploy.check_item_access(api, F_WS, {F_ADMIN, F_SP}, reader)
        return None
    except SystemExit as e:
        assert F_READER not in str(e) and F_OTHER not in str(e)
        return str(e)


@pytest.mark.parametrize('users, item_type, needle', [
    ([grant(F_ADMIN, ['Read', 'Write', 'Reshare']), grant(F_SP, ['Read', 'Write'], 'ServicePrincipal')], 'Lakehouse', None),
    ([grant(F_READER, ['Read'], 'ServicePrincipal')], 'Lakehouse', None),
    ([grant(F_READER, ['Read'], 'ServicePrincipal')], 'SQLEndpoint', None),
    ([grant(F_READER, ['Read'], 'ServicePrincipal', ['ReadData'])], 'Lakehouse', 'more than Read'),
    ([grant(F_READER, ['Read', 'Reshare'], 'ServicePrincipal')], 'Lakehouse', 'more than Read'),
    ([grant(F_READER, ['Read'], 'ServicePrincipal')], 'SemanticModel', 'probe reader holds access'),
    ([grant(F_OTHER, ['Read'])], 'Lakehouse', 'without a workspace role'),
    ([grant(F_OTHER, ['Read'], 'Group')], 'Report', 'a group'),
])
def test_item_access(users, item_type, needle):
    err = run_items(users, item_type)
    assert (err is None) if needle is None else (needle in err)


def test_item_access_fails_closed():
    assert 'admin APIs' in run_items([], status=403)
    assert run_items([grant(F_READER, ['Read'])], reader=None) is not None  # no reader configured: any extra grant fails


def test_item_access_follows_pages():
    users = f'{deploy.FABRIC}/admin/workspaces/{F_WS}/items/{F_LH}/users'
    api = FakeApi({('GET', ITEMS): (200, {'value': [{'id': F_LH, 'type': 'Lakehouse'}]}),
                   ('GET', users): (200, {'accessDetails': [grant(F_ADMIN, ['Read'])], 'continuationToken': 'p2'}),
                   ('GET', f'{users}?type=Lakehouse&continuationToken=p2'): (200, {'accessDetails': [grant(F_OTHER, ['Read'])]})})
    with pytest.raises(SystemExit, match='without a workspace role'):
        deploy.check_item_access(api, F_WS, {F_ADMIN, F_SP}, F_READER)


def test_item_access_names_the_item_type():
    # the admin API answers 404 EntityNotFound for a Report or SemanticModel queried without ?type=
    api = FakeApi({('GET', ITEMS): (200, {'value': [{'id': F_LH, 'type': 'SemanticModel'}]}),
                   ('GET', f'{deploy.FABRIC}/admin/workspaces/{F_WS}/items/{F_LH}/users'): (200, {'accessDetails': []})})
    deploy.check_item_access(api, F_WS, {F_ADMIN, F_SP}, F_READER)
    assert ('GET', f'{deploy.FABRIC}/admin/workspaces/{F_WS}/items/{F_LH}/users?type=SemanticModel') in api.calls


# ---------- FAB-007: role members set by the deploy ----------
F_GROUP = '77777777-7777-7777-7777-777777777777'


def test_role_groups_unset_means_no_members(tmp_path):
    assert deploy.parse_role_groups(None) == {} and deploy.parse_role_groups('  ') == {}
    assert deploy.stage_workspace({}, tmp_path / 'ws') == ROOT / 'fabric/workspace'


@pytest.mark.parametrize('mapping, needle', [
    ({'Workforce': {'manager': {'id': F_GROUP, 'email': 'g1@example.test'},
                    'hr_partner': {'id': F_GROUP, 'email': 'g2@example.test'}}}, 'two roles of Workforce'),
    ({'Workforce': {'manager': {'id': F_OTHER, 'email': 'g1@example.test'},
                    'hr_partner': {'id': F_GROUP, 'email': 'G1@example.test'}}}, 'two roles of Workforce'),
    ({'Nope': {'manager': {'id': F_GROUP, 'email': 'g@example.test'}}}, 'does not write'),
    ({'Workforce': {'nope': {'id': F_GROUP, 'email': 'g@example.test'}}}, 'not one of its roles'),
    ({'Workforce': {F_GROUP: {'id': F_GROUP, 'email': 'g@example.test'}}}, 'not one of its roles'),
    ({F_GROUP: {'manager': {'id': F_GROUP, 'email': 'g@example.test'}}}, 'does not write'),
    ({'Workforce': {'manager': {'id': 'x', 'email': 'g@example.test'}}}, 'object id'),
    ({'Workforce': {'manager': {'id': F_GROUP, 'email': "o'brien"}}}, 'object id'),
    ({'Workforce': {'manager': F_GROUP}}, 'object id'),
])
def test_role_groups_refuse_bad_mappings(mapping, needle):
    with pytest.raises(SystemExit) as e:
        deploy.parse_role_groups(json.dumps(mapping))
    assert needle in str(e.value) and F_GROUP not in str(e.value) and '@example' not in str(e.value)


def test_same_group_may_serve_different_models(tmp_path):
    g = {'id': F_GROUP, 'email': 'fin@example.test'}
    groups = deploy.parse_role_groups(json.dumps({'Workforce': {'manager': g}, 'Finance': {'invoice_approver': g}}))
    ws = deploy.stage_workspace(groups, tmp_path / 'ws')
    role = (ws / 'Workforce.SemanticModel/definition/roles/manager.tmdl').read_text()
    assert "\tmember 'fin@example.test' = group\n" in role
    assert role.index('member ') > role.rindex('tablePermission')   # members come after permissions in TMDL
    # the committed workspace is untouched
    assert 'member ' not in (ROOT / 'fabric/workspace/Workforce.SemanticModel/definition/roles/manager.tmdl').read_text()


def test_model_shares_accept_only_the_models_own_group_with_read():
    def check(users, groups):
        api = FakeApi({('GET', MODEL_USERS): (200, {'value': users})})
        deploy.check_model_shares(api, F_WS, F_LH, {F_SP}, groups)
    check([{'identifier': F_GROUP, 'principalType': 'Group', 'datasetUserAccessRight': 'Read'}], {F_GROUP})
    for right in ('ReadReshare', 'ReadExplore', 'ReadWriteReshareExplore'):
        with pytest.raises(SystemExit, match='group'):
            check([{'identifier': F_GROUP, 'principalType': 'Group', 'datasetUserAccessRight': right}], {F_GROUP})
    with pytest.raises(SystemExit, match='group'):
        check([{'identifier': F_OTHER, 'principalType': 'Group', 'datasetUserAccessRight': 'Read'}], {F_GROUP})


def test_item_access_accepts_a_role_group_only_on_its_model():
    def run(item_type, perms, extra=()):
        api = FakeApi({('GET', ITEMS): (200, {'value': [{'id': F_LH, 'type': item_type}]}),
                       ('GET', f'{deploy.FABRIC}/admin/workspaces/{F_WS}/items/{F_LH}/users'):
                           (200, {'accessDetails': [grant(F_GROUP, perms, 'Group', extra)]})})
        deploy.check_item_access(api, F_WS, {F_ADMIN, F_SP}, F_READER, {F_LH: {F_GROUP}})
    run('SemanticModel', ['Read'])
    for args in (('SemanticModel', ['Read', 'Reshare']), ('SemanticModel', ['Read'], ['Build']),
                 ('Lakehouse', ['Read']), ('Report', ['Read'])):
        with pytest.raises(SystemExit, match='a group'):
            run(*args)


def test_grant_model_read_is_idempotent():
    """FAB-007: a rerun does not post a second grant for a group that already holds Read."""
    calls = []

    class Api:
        def call(self, method, url, scope=None, **kw):
            calls.append((method, kw.get('json')))

            class R:
                def json(self_inner):
                    return {'value': [{'identifier': F_GROUP.upper(), 'principalType': 'Group',
                                       'datasetUserAccessRight': 'Read'}]}
            return R()
    deploy.grant_model_read(Api(), F_WS, F_LH, F_GROUP)
    assert [m for m, _ in calls] == ['GET']
    calls.clear()
    deploy.grant_model_read(Api(), F_WS, F_LH, F_OTHER)
    assert [m for m, _ in calls] == ['GET', 'POST'] and calls[1][1]['datasetUserAccessRight'] == 'Read'


def test_mask_masks_each_line(monkeypatch, capsys):
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    deploy.mask('Ab@x.test\nsecond')
    assert capsys.readouterr().out.splitlines() == ['::add-mask::Ab@x.test', '::add-mask::second']


def test_no_role_links_rows_through_a_secured_key():
    """Third review of FAB-007/010: a relationship filters through a secured column, so where a role cannot read
    either key of a relationship, one of its two tables must be hidden whole."""
    for spec, out_dir in (('model', 'out'), ('model/finance', 'out/finance'), ('model/psa', 'out/psa')):
        rels = list(csv.DictReader(open(ROOT / f'fabric/{spec}/relationships.csv')))
        out = json.loads((ROOT / f'fabric/{out_dir}/model.json').read_text())
        for r in out['roles']:
            for rel in rels:
                ft, tt = rel['from_table'], rel['to_table']
                if ft in r['hidden_tables'] or tt in r['hidden_tables']:
                    continue
                assert rel['from_column'] not in r['hidden_columns'].get(ft, []), (spec, r['code'], ft, tt)
                assert rel['to_column'] not in r['hidden_columns'].get(tt, []), (spec, r['code'], ft, tt)


def test_scope_table_shows_only_the_roles_own_rows():
    for d in (ROOT / 'fabric/workspace').glob('*.SemanticModel/definition/roles/*.tmdl'):
        lines = [l for l in d.read_text().splitlines() if re.match(r'\ttablePermission \w*sec_\w+ = ', l)]
        assert lines, d
        for line in lines:
            assert f'[role_code] = "{d.stem}"' in line, d
