"""INT-007: a local MCP server (stdio) for the engine tools in ie/tools.py.

    python3 -m ie.mcp_server [--workspace DIR]        (run from engine/; DIR defaults to ~/.local/share/ie-engine)

Who is signed in: the operating-system account that started the process. A stdio server is started by the person's
own MCP client on their own machine, so the OS sign-in is the sign-in, and the caller is recorded as "os:<account>".
There is no network transport here, on purpose: the anonymous map endpoint (/mcp, mcp/server.js) must stay
metadata-only with its six tools (SEC-017), and a hosted engine server belongs behind the AI platform's sign-in. A host
that adds one passes the verified subject to tools.Session; the tools refuse to run without one.

Outputs and the audit log (audit.jsonl) go under the workspace folder, outside the repository, so a caller's spec
or decisions never land in a commit or on the public site.
"""
import argparse, json, os, pwd, sys
from . import tools

PROTOCOL = '2025-06-18'
SUPPORTED = ('2025-06-18', '2025-03-26', '2024-11-05')


def os_caller():
    return 'os:' + pwd.getpwuid(os.getuid()).pw_name


def handle(session, msg):
    """One JSON-RPC message in, one response out (None for notifications)."""
    mid, method, params = msg.get('id'), msg.get('method'), msg.get('params') or {}
    if mid is None:
        return None
    if not isinstance(params, dict):
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32602, 'message': 'params must be an object'}}
    ok = lambda result: {'jsonrpc': '2.0', 'id': mid, 'result': result}
    if method == 'initialize':
        return ok({'protocolVersion': params.get('protocolVersion') if params.get('protocolVersion') in SUPPORTED else PROTOCOL, 'capabilities': {'tools': {}},
                   'serverInfo': {'name': 'workday-integration-engine', 'version': '1'},
                   'instructions': 'Integration engine tools: check_spec, resolve, pick_pattern, compile, validate_output. '
                                   'Pass the spec as YAML text. Calls are logged against the signed-in OS account.'})
    if method == 'ping':
        return ok({})
    if method == 'tools/list':
        return ok({'tools': tools.tool_list()})
    if method == 'tools/call':
        try:
            res = session.call(params.get('name'), params.get('arguments') or {})
        except tools.Refused as e:
            return ok({'content': [{'type': 'text', 'text': f'Refused: {e}'}], 'isError': True})
        return ok({'content': [{'type': 'text', 'text': json.dumps(res, ensure_ascii=False, default=str)}],
                   'structuredContent': res, 'isError': False})
    return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': f'method not found: {method}'}}


def serve(session, inp=sys.stdin, out=sys.stdout):
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}}
        else:
            if not isinstance(msg, dict):
                resp = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'invalid request'}}
            else:
                try:
                    resp = handle(session, msg)
                except Exception as e:  # never let one bad message stop the server
                    resp = {'jsonrpc': '2.0', 'id': msg.get('id'), 'error': {'code': -32603, 'message': f'internal error: {type(e).__name__}'}}
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False, default=str) + '\n')
            out.flush()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--workspace', default=os.path.expanduser('~/.local/share/ie-engine'))
    a = ap.parse_args(argv)
    session = tools.Session(os_caller(), os.path.join(a.workspace, 'runs'), os.path.join(a.workspace, 'audit.jsonl'))
    serve(session)


if __name__ == '__main__':
    main()
