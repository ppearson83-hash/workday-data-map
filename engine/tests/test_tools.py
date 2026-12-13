"""INT-007: engine stages as MCP tools for a signed-in caller (ie/tools.py, ie/mcp_server.py)."""
import hashlib, io, json, os, re, subprocess, sys
import pytest, yaml
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import mcp_server, specmodel, tools, validate

ENGINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
REPO = os.path.dirname(ENGINE)
EX = os.path.join(ENGINE, 'examples')
EXAMPLES = ('papdis', 'scim', 'census')


def text(*p):
    return open(os.path.join(*p), encoding='utf-8').read()


def args(name):
    a = {'spec': text(EX, name, 'spec.yaml')}
    if os.path.exists(os.path.join(EX, name, 'decisions.yaml')):
        a['decisions'] = text(EX, name, 'decisions.yaml')
    return a


@pytest.fixture
def session(tmp_path):
    return tools.Session('os:tester', str(tmp_path / 'runs'), str(tmp_path / 'audit.jsonl'))


def audit(session):
    return [json.loads(l) for l in open(session.audit_path, encoding='utf-8')]


def tree_hash(*roots):
    h = hashlib.sha256()
    for root in roots:
        for d, dirs, files in sorted(os.walk(root)):
            dirs[:] = sorted(x for x in dirs if x != '__pycache__')
            for f in sorted(files):
                p = os.path.join(d, f)
                h.update(os.path.relpath(p, REPO).encode() + b'\0' + open(p, 'rb').read())
    return h.hexdigest()


@pytest.mark.parametrize('name', EXAMPLES)
def test_compile_matches_the_command_line_build(session, name):
    """compile writes the same files, byte for byte, as `python -m ie build` committed for each example."""
    r = session.call('compile', args(name))
    committed = os.path.join(EX, name, 'out')
    want = sorted(os.path.relpath(os.path.join(d, f), committed) for d, _, fs in os.walk(committed) for f in fs)
    assert r['files'] == want
    for rel in want:
        assert open(os.path.join(r['out'], rel), 'rb').read() == open(os.path.join(committed, rel), 'rb').read(), rel
    assert r['out'].startswith(session.workspace + os.sep)


@pytest.mark.parametrize('name', EXAMPLES)
def test_resolve_pick_check_and_validate_match_the_command_line(session, name):
    out = os.path.join(EX, name, 'out')
    a = args(name)
    assert session.call('resolve', a)['mapping'] == yaml.safe_load(text(out, 'mapping.yaml'))
    integ = yaml.safe_load(text(out, 'build', 'integration.yaml'))
    p = session.call('pick_pattern', {'spec': a['spec']})
    assert (p['primary'], p['add_ons']) == (integ['pattern'], integ['add_ons'])
    spec = yaml.safe_load(a['spec'])
    c = session.call('check_spec', {'spec': a['spec']})
    assert (c['valid'], c['problems']) == (True, specmodel.validate(spec))
    report = json.load(open(os.path.join(out, 'test', 'test_report.json')))
    produced = next(f for f in os.listdir(os.path.join(out, 'test')) if f.startswith('output_runtime.'))
    v = session.call('validate_output', {'spec': a['spec'], 'output': text(out, 'test', produced)})
    assert v['validation'] == report['validation'] == validate.validate(spec, text(out, 'test', produced))


def test_every_result_and_audit_row_carries_the_map_version(session):
    a = args('scim')
    version = yaml.safe_load(text(EX, 'scim', 'out', 'mapping.yaml'))['map']['map_version']
    for tool, kw in (('check_spec', {'spec': a['spec']}), ('resolve', a), ('pick_pattern', {'spec': a['spec']}), ('compile', a)):
        assert session.call(tool, kw)['map_version'] == version, tool
    rows = audit(session)
    assert [r['tool'] for r in rows] == ['check_spec', 'resolve', 'pick_pattern', 'compile']
    assert all(r['caller'] == 'os:tester' and r['outcome'] == 'ok' and r['map_version'] == version for r in rows)
    assert all(r['spec_sha256'] == hashlib.sha256(a['spec'].encode()).hexdigest() for r in rows)


def test_audit_log_never_holds_the_spec_or_decisions(session):
    a = args('papdis')
    session.call('compile', a)
    log = open(session.audit_path, encoding='utf-8').read()
    for line in (a['spec'] + a['decisions']).splitlines():
        line = line.strip()
        if len(line) > 24:
            assert line not in log


def test_no_signed_in_caller_no_tools(tmp_path):
    for who in ('', '   ', None):
        with pytest.raises(tools.Refused, match='signed-in caller'):
            tools.Session(who, str(tmp_path), str(tmp_path / 'audit.jsonl'))


def test_caller_comes_from_the_transport_not_the_arguments(session):
    a = args('scim')
    with pytest.raises(tools.Refused, match='unknown arguments'):
        session.call('compile', {**a, 'caller': 'someone-else'})
    with pytest.raises(tools.Refused, match='unknown tool'):
        session.call('deploy', a)
    assert [(r['tool'], r['outcome']) for r in audit(session)] == [('compile', 'refused'), ('deploy', 'refused')]
    assert not os.path.exists(session.workspace)


def test_not_ready_specs_are_refused_and_logged(session):
    spec = yaml.safe_load(text(EX, 'scim', 'spec.yaml'))
    spec['records'][0]['fields'][0]['unsure'] = 'adapter guessed the type'
    s = yaml.safe_dump(spec)
    c = session.call('check_spec', {'spec': s})
    assert c['unsure'] and c['unsure'][0]['reason'] == 'adapter guessed the type'
    for tool in ('resolve', 'pick_pattern', 'compile'):
        with pytest.raises(tools.Refused, match='spec not ready'):
            session.call(tool, {'spec': s})
    for bad in ('[1, 2]', ': : :', None, 42):
        with pytest.raises(tools.Refused):
            session.call('check_spec', {'spec': bad})
    assert [r['outcome'] for r in audit(session)] == ['ok'] + ['refused'] * 7
    assert not os.path.exists(session.workspace)


def test_tools_are_read_only_against_the_map_and_the_repository(session):
    roots = [os.path.join(ENGINE, 'knowledge'), os.path.join(ENGINE, 'examples'), os.path.join(REPO, 'data'),
             os.path.join(REPO, 'mcp', 'data')]
    before = tree_hash(*roots)
    for name in EXAMPLES:
        session.call('compile', args(name))
        session.call('resolve', args(name))
    assert tree_hash(*roots) == before


def test_no_engine_tool_on_the_anonymous_map_endpoint():
    """SEC-017: /mcp (mcp/server.js) keeps only its read-only map tools; mcp/test/server.test.js asserts the exact list."""
    js = text(REPO, 'mcp', 'server.js')
    registered = set(re.findall(r"\{\s*name:\s*'([a-z_]+)'", js))
    assert registered == {'find_object', 'describe_table', 'trace_chain', 'list_operations_for', 'who_can_see',
                          'compare_to_target_schema', 'list_checks', 'explain_check', 'search_map'}
    assert not registered & set(tools.TOOLS)
    assert 'ie.tools' not in js and 'ie/tools' not in js


def test_stdio_server_speaks_mcp(session):
    a = args('scim')
    msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
            {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'pick_pattern', 'arguments': {'spec': a['spec']}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'compile', 'arguments': {'spec': '[]'}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'resources/list'}]
    out = io.StringIO()
    mcp_server.serve(session, io.StringIO('\n'.join(json.dumps(m) for m in msgs) + '\nnot json\n'), out)
    r = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [x['id'] for x in r] == [1, 2, 3, 4, 5, None]
    assert r[0]['result']['protocolVersion'] == '2025-06-18'
    listed = {t['name']: t for t in r[1]['result']['tools']}
    assert set(listed) == set(tools.TOOLS)
    assert all(t['inputSchema']['additionalProperties'] is False and t['annotations']['destructiveHint'] is False for t in listed.values())
    assert [n for n, t in listed.items() if not t['annotations']['readOnlyHint']] == ['compile']
    assert r[2]['result']['isError'] is False and r[2]['result']['structuredContent']['primary']
    assert r[3]['result']['isError'] is True and 'Refused' in r[3]['result']['content'][0]['text']
    assert r[4]['error']['code'] == -32601 and r[5]['error']['code'] == -32700


def test_server_process_signs_in_as_the_os_account(tmp_path):
    msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'check_spec', 'arguments': {'spec': text(EX, 'scim', 'spec.yaml')}}}]
    p = subprocess.run([sys.executable, '-m', 'ie.mcp_server', '--workspace', str(tmp_path)], cwd=ENGINE, text=True,
                       input='\n'.join(json.dumps(m) for m in msgs) + '\n', capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)['result']['structuredContent']['valid'] is True
    row = json.loads(open(tmp_path / 'audit.jsonl').read())
    assert row['caller'] == mcp_server.os_caller() and row['outcome'] == 'ok'


def test_malformed_input_is_logged_and_the_server_keeps_running(session):
    a = args('scim')
    msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'resolve', 'arguments': {'spec': a['spec'], 'decisions': 'fields: [1]'}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'compile', 'arguments': {'spec': a['spec'], 'decisions': 'fields: 5'}}},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'check_spec', 'arguments': 'abc'}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': ['x'], 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': [1]},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'check_spec', 'arguments': {'spec': a['spec']}}}]
    out = io.StringIO()
    mcp_server.serve(session, io.StringIO('\n'.join(json.dumps(m) for m in msgs) + '\n'), out)
    r = {x['id']: x for x in map(json.loads, out.getvalue().splitlines())}
    assert sorted(r) == [1, 2, 3, 4, 5, 6]
    assert all(r[i]['result']['isError'] for i in (1, 2, 3, 4)) and r[5]['error']['code'] == -32602
    assert r[6]['result']['isError'] is False
    rows = audit(session)
    assert [x['outcome'] for x in rows] == ['error', 'error', 'refused', 'refused', 'ok']
    assert not os.path.exists(session.workspace) or not os.listdir(session.workspace)


def test_caller_folders_stay_inside_the_runs_folder_and_never_collide(tmp_path):
    runs = os.path.realpath(tmp_path / 'runs')
    seen = set()
    for who in ('..', '.', 'a+b@x', 'a/b@x', '../../etc', 'x' * 200, 'x' * 201):
        s = tools.Session(who, str(tmp_path / 'runs'), str(tmp_path / 'audit.jsonl'))
        assert os.path.dirname(s.workspace) == runs and os.path.basename(s.workspace) not in ('.', '..')
        seen.add(s.workspace)
    assert len(seen) == 7


def test_initialize_answers_only_a_supported_protocol(session):
    r = mcp_server.handle(session, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '1999-01-01'}})
    assert r['result']['protocolVersion'] == mcp_server.PROTOCOL


def test_sign_off_reaches_compile_and_resolve_names_what_it_needs(session):
    """INT-016: a sensitive optional field the caller wants sent needs the sign-off; the tools carry it."""
    dec = yaml.safe_load(text(EX, 'papdis', 'decisions.yaml'))
    dec['fields']['national_insurance_number'] = {'send_reason': 'Provider matches members by NI number'}
    a = {'spec': text(EX, 'papdis', 'spec.yaml'), 'decisions': yaml.safe_dump(dec)}
    assert any('NationalInsuranceNumber' in g for g in session.call('resolve', a)['signoff_gaps'])
    with pytest.raises(tools.Refused, match='sign-off'):
        session.call('compile', a)
    ok = session.call('compile', {**a, 'signoff': yaml.safe_dump({'sensitive_optional': [{'field': 'national_insurance_number'}]})})
    assert 'signoff_gaps' not in session.call('resolve', {**a, 'signoff': yaml.safe_dump({'sensitive_optional': ['national_insurance_number']})})
    assert ok['run_id']


def test_validate_output_checks_minimisation_when_given_decisions(session):
    out = text(EX, 'papdis', 'out', 'test', 'output_runtime.csv')
    a = {'spec': text(EX, 'papdis', 'spec.yaml'), 'output': out}
    assert session.call('validate_output', a)['minimisation'].startswith('not checked')
    assert session.call('validate_output', {**a, 'decisions': text(EX, 'papdis', 'decisions.yaml')})['minimisation']['status'] == 'pass'
    dec = yaml.safe_load(text(EX, 'papdis', 'decisions.yaml'))
    del dec['fields']['title']                                   # Title is in the file but now has no reason
    r = session.call('validate_output', {**a, 'decisions': yaml.safe_dump(dec)})['minimisation']
    assert r['status'] == 'fail' and {i['field'] for i in r['sent_without_reason']} == {'Title'}



def test_compile_never_writes_signatures_from_the_caller(session):
    """INT-015: only sensitive_optional is taken from a tool call, so compile cannot produce a signed-off folder."""
    fake = {'mapping_sha256': 'x' * 64, 'signed': [{'role': 'hr_owner', 'name': 'Anyone', 'at': '2026-12-02'}],
            'sensitive_optional': [{'field': 'title'}]}
    r = session.call('compile', {**args('scim'), 'signoff': yaml.safe_dump(fake)})
    written = yaml.safe_load(open(os.path.join(os.path.dirname(r['out']), 'signoff.yaml')))
    assert written == {'sensitive_optional': [{'field': 'title'}]}
    assert r['result']['test']['signoff']['status'] == 'not valid'
