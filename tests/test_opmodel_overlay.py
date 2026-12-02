"""Private tenant overlay (OPM-002): compares documented teams with routed step history. Synthetic rows only."""
import json
import os

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location('opmodel_overlay', os.path.join(ROOT, 'opmodel', 'overlay.py'))
overlay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(overlay)

TEAMS = json.load(open(os.path.join(ROOT, 'opmodel/teams.json')))
MODEL = {
    'teams': [{'id': t['id'], 'name': t['id']} for t in TEAMS['teams']],
    'processes': [{'bp_id': 'supplier_invoice_event', 'name': 'Supplier Invoice Event', 'area': 'Suppliers and payables'},
                  {'bp_id': 'hire', 'name': 'Hire', 'area': 'Staffing and job changes'},
                  {'bp_id': 'benefit_change', 'name': 'Benefit Change (Benefit Event)', 'area': 'Benefits'}],
    'links': [{'bp_id': 'supplier_invoice_event', 'team': 'ap', 'role': 'initiates', 'source': 'docs'},
              {'bp_id': 'supplier_invoice_event', 'team': 'ap', 'role': 'approves', 'source': 'docs'},
              {'bp_id': 'hire', 'team': 'hrbp', 'role': 'approves', 'source': 'docs'}],
    'raci': [],
}


def row(defn, st, group=None):
    r = {'businessProcessDefinition': {'descriptor': defn}, 'stepType': {'descriptor': st}}
    if group is not None:
        r['workflowStepSecurityGroup'] = [{'descriptor': g} for g in group]
    return r


def test_compare_confirms_contradicts_and_aliases():
    rows = [row('Supplier Invoice Event (Default Definition)', 'Initiation', ['Accounts Payable Specialist']),
            row('Supplier Invoice Event (Default Definition)', 'Approval', ['Cost Center Manager']),
            row('Supplier Invoice Event (Default Definition)', 'Approval', ['Made Up Group']),
            row('Hire for Some Org', 'Initiation', [])]
    o = overlay.build(rows, MODEL, TEAMS, {'Made Up Group': 'controllership'})
    p = {x['process']: x for x in o['process_rows']}
    si = p['Supplier Invoice Event']
    assert si['bp_id'] == 'supplier_invoice_event'
    assert si['compare']['initiates']['confirmed'] == ['ap']
    assert si['compare']['approves'] == {'confirmed': [], 'documented_only': ['ap'], 'tenant_only': ['controllership', 'people_managers']}
    hire = p['Hire for Some Org']
    assert hire['bp_id'] == 'hire' and hire['documented_approval_never_ran']
    assert hire['compare']['approves'] == {'not_recorded': ['hrbp']}
    assert o['unmapped_groups'] == {}


def test_unmapped_groups_are_listed_and_same_group_flagged():
    rows = [row('Supplier Invoice Event', 'Initiation', ['Odd Group']), row('Supplier Invoice Event', 'Approval', ['Odd Group'])]
    o = overlay.build(rows, MODEL, TEAMS, {})
    assert o['unmapped_groups'] == {'Odd Group': 2}
    assert o['process_rows'][0]['same_group_start_and_approve'] == ['Odd Group']


def test_extract_without_groups_reports_step_types_only():
    o = overlay.build([row('Supplier Invoice Event', 'Approval')], MODEL, TEAMS, {})
    assert o['group_read'] is False and 'summary' not in o
    assert o['process_rows'][0]['steps'] == {'approval': 1}
    assert 'no routed security group' in overlay.report(o, MODEL)


def test_refuses_to_write_inside_the_repository(tmp_path):
    with pytest.raises(overlay.storemod.StoreError):
        overlay.storemod.root(os.path.join(ROOT, 'opmodel', 'private'))


def test_published_model_carries_no_links():
    """The link list is built only on request for the overlay; the published file stays aggregates."""
    m = json.load(open(os.path.join(ROOT, 'opmodel/operating_model.json')))
    assert 'links' not in m and 'processes' not in m


def test_names_with_notes_and_initiator_only_steps():
    rows = [row('Benefit Change (Default Definition)', 'Initiation', ['Initiator']),
            row('Hire (Default Definition) for Some Org', 'Approval', ['HR Partner'])]
    o = overlay.build(rows, MODEL, TEAMS, {})
    p = {x['process']: x for x in o['process_rows']}
    assert p['Benefit Change']['bp_id'] == 'benefit_change'
    assert p['Hire for Some Org']['bp_id'] == 'hire'
    assert p['Hire for Some Org']['compare']['approves']['confirmed'] == ['hrbp']
    si = overlay.build([row('Supplier Invoice Event', 'Initiation', ['Initiator'])], MODEL, TEAMS, {})
    assert si['process_rows'][0]['compare']['initiates'] == {'not_recorded': ['ap']}


def gated(defn, st, roles):
    return {'businessProcessName': {'descriptor': defn}, 'stepType': {'descriptor': st},
            'awaitingRoles': [{'descriptor': g} for g in roles]}


def test_a_gated_pull_shows_teams_from_awaiting_roles_and_writes_no_role_name(tmp_path):
    # OPM-004: roles become teams by group name, alias or role word; no role name reaches the output (SEC-043)
    secret = 'Zqxalpha Close Committee'
    rows = [gated('Supplier Invoice Event', 'Initiation', ['Accounts Payable Specialist']),
            gated('Supplier Invoice Event', 'Approval', ['Accounts Payable Operations Lead']),
            gated('Supplier Invoice Event', 'Approval', [secret]),
            gated('Hire', 'Approval', ['Regional HR Partner']),          # a role word: hr partner -> hrbp
            gated('Hire', 'Approval', [])]                              # a completed step may carry no role
    o = overlay.build(rows, MODEL, TEAMS, {})
    assert o['who_from'] == 'awaiting roles (gated pull)' and o['group_read']
    p = {x['process']: x for x in o['process_rows']}
    assert p['Supplier Invoice Event']['compare']['approves']['confirmed'] == ['ap']
    assert p['Supplier Invoice Event']['compare']['initiates']['confirmed'] == ['ap']
    # a role word alone never confirms: it is reported apart
    assert p['Hire']['compare']['approves'] == {'not_recorded': ['hrbp']}
    assert p['Hire']['tenant_role_word_only'] == {'approves': {'hrbp': 1}} and o['teams_by_role_word'] == {'hrbp': 1}
    assert o['unmapped_groups'] == {'roles': 1, 'steps': 1}, 'unclaimed roles are counted, never named'
    assert all('groups' not in x for x in o['process_rows'])
    model = dict(MODEL, teams=MODEL['teams'])
    for text in (json.dumps(o), overlay.report(o, model)):
        assert 'Zqxalpha' not in text and 'Regional' not in text and 'Operations Lead' not in text
    # an alias claims it on the next run, still without writing its name
    o2 = overlay.build(rows, MODEL, TEAMS, {secret: 'controllership'})
    assert o2['unmapped_groups'] == {'roles': 0, 'steps': 0} and 'Zqxalpha' not in json.dumps(o2)


def test_a_gated_same_role_start_and_approve_is_named_by_team_only():
    rows = [gated('Supplier Invoice Event', 'Initiation', ['Odd Role']), gated('Supplier Invoice Event', 'Approval', ['Odd Role']),
            gated('Hire', 'Initiation', ['HR Partner']), gated('Hire', 'Approval', ['HR Partner'])]
    p = {x['process']: x for x in overlay.build(rows, MODEL, TEAMS, {})['process_rows']}
    assert p['Supplier Invoice Event']['same_group_start_and_approve'] == ['unclaimed']
    assert p['Hire']['same_group_start_and_approve'] == ['hrbp']


def test_every_role_code_names_a_team():
    ids = {t['id'] for t in TEAMS['teams']}
    assert set(TEAMS['role_codes'].values()) <= ids
    words = overlay.role_words()
    assert words and all(t in ids for _, t in words)


def test_a_gated_extract_and_a_capture_together_are_refused():
    # security review of OPM-004: mixed input would switch the redaction off for the gated rows
    with pytest.raises(ValueError):
        overlay.build([gated('Hire', 'Approval', ['Odd Role']), row('Hire', 'Approval', ['HR Partner'])], MODEL, TEAMS, {})


def test_a_sensitive_role_is_never_claimed_by_a_role_word():
    rows = [gated('Hire', 'Approval', [r]) for r in ('Security Manager', 'Payroll Manager', 'Employee Relations Investigator',
                                                    'Finance Director', 'Workers Council')]
    o = overlay.build(rows, MODEL, TEAMS, {})
    assert o['teams_by_role_word'] == {} and o['unmapped_groups'] == {'roles': 5, 'steps': 5}
    assert all('tenant_role_word_only' not in p for p in o['process_rows'])


def test_aliases_must_name_a_team():
    with pytest.raises(ValueError):
        overlay.build([gated('Hire', 'Approval', ['Odd Role'])], MODEL, TEAMS, {'Odd Role': 'not_a_team'})


def test_a_gated_same_role_check_ignores_case_and_names_teams_only():
    rows = [gated('Hire', 'Initiation', ['odd role']), gated('Hire', 'Approval', ['Odd Role']),
            gated('Supplier Invoice Event', 'Initiation', ['Regional HR Partner']),
            gated('Supplier Invoice Event', 'Approval', ['Regional HR Partner'])]
    p = {x['process']: x for x in overlay.build(rows, MODEL, TEAMS, {})['process_rows']}
    assert p['Hire']['same_group_start_and_approve'] == ['unclaimed']
    assert p['Supplier Invoice Event']['same_group_start_and_approve'] == ['unclaimed'], 'a role word never names it'


def test_main_writes_no_gated_role_or_organisation_name(tmp_path):
    out, src = tmp_path / 'out', tmp_path / 'pull' / 'extract'
    out.mkdir()
    src.mkdir(parents=True)
    rows = [gated('Hire for Zqxorg Ltd', 'Initiation', ['Odd Role']), gated('Hire for Zqxorg Ltd', 'Approval', ['Odd Role']),
            gated('Supplier Invoice Event', 'Approval', ['Ödd Rôle Approvers', 'HR Partner'])]
    (src / 'wql_any-businessProcessSteps.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    overlay.main([str(out), str(tmp_path / 'pull')])
    for name in ('overlay.json', 'overlay.md'):
        text = (out / name).read_text(encoding='utf-8')
        assert (out / name).stat().st_mode & 0o077 == 0
        for secret in ('Odd Role', 'odd role', 'Ödd', 'Rôle', 'Zqxorg'):
            assert secret not in text, (name, secret)
    o = json.loads((out / 'overlay.json').read_text(encoding='utf-8'))
    assert o['who_from'] == 'awaiting roles (gated pull)' and o['unmapped_groups'] == {'roles': 2, 'steps': 3}
