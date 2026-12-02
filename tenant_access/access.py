#!/usr/bin/env python3
"""TH-020: the one tenant access layer. Stdlib only.

Every Python read of a Workday tenant in this project goes through here, and through security's pull gate under it:

- `check_read(tool, args)`: the read-only rules for the four read tools (WQL, REST GET, SOAP Get_, custom report),
  from `tenant_access/read_rules.json`. The live MCP (`mcp/live.js`) checks the same file through `tenant_access/rules.mjs`, so the
  rules are written once. Anything that is not one of the four read tools (a SOAP or REST write tool, a metadata
  tool) is refused here.
- `Reader(gate, session, covers_for)`: a health runner `call(tool, args)` that sends each read through the gate of an
  open pull (`security/pull_gate`, SEC-020): it signs in with the run's credential (environment only, never a file we
  keep, `assessment/connector` Session), pins the one named tenant, refuses anything but GET and a SOAP Get_ POST, and
  counts every object read for the signed pull record. The connector's transport, URLs and SOAP parser are reused.
- `open_reader(...)`: opens the pull (every precondition of the gate) and returns the gate and its Reader.

    python3 tenant_access/access.py build    # regenerate tenant_access/read_rules.mjs from read_rules.json
    python3 tenant_access/access.py check    # fail when read_rules.mjs is stale

Who uses it today, and what the other paths to a tenant must change to use it: tenant_access/ADOPTION.md.
"""
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RULES_JSON = HERE / 'read_rules.json'
RULES_MJS = HERE / 'read_rules.mjs'
for p in (ROOT / 'security' / 'pull_gate', ROOT / 'assessment' / 'connector'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

RULES = json.loads(RULES_JSON.read_text())
READ_TOOLS = tuple(RULES['tools'])
MAX_ROWS = 200_000  # one read's rows held in memory; a larger source is a bulk pull (assessment/connector)


class Refused(ValueError):
    """A call the read-only rules do not allow. Nothing was sent."""


def _rx(rule):
    """The rule's regular expression read as JavaScript reads it: ASCII only, and a final $ only at the very end
    (Python's $ also matches before a trailing newline)."""
    pat = rule['pattern'] if 'pattern' in rule else rule['forbid']
    if pat.endswith('$') and not pat.endswith('\\$'):
        pat = pat[:-1] + r'\Z'
    return re.compile(pat, re.ASCII | (re.I if 'i' in rule.get('flags', '') else 0))


_SEG = _rx(RULES['segment'])


def check_read(tool, args):
    """Refuse a call that is not a read under the shared rules. Returns None when it is allowed."""
    spec = RULES['tools'].get(tool)
    if spec is None:
        raise Refused(f'{tool} is not a read tool ({", ".join(READ_TOOLS)})')
    if not isinstance(args, dict):
        raise Refused('arguments must be an object.')
    extra = sorted(set(args) - set(spec['args']))
    if extra:
        raise Refused(f'Unknown argument "{extra[0]}". Allowed: {", ".join(spec["args"])}.')
    for c in spec['checks']:
        f = c['field']
        v = args.get(f)
        if v is None:
            if c.get('optional') or c.get('params'):
                continue
            raise Refused(f'Missing required argument "{f}".')
        if c.get('params'):
            p = RULES['params']
            key = _rx(p['key'])
            if not isinstance(v, dict) or len(v) > p['max_keys'] or any(
                    not isinstance(x, str) or not key.match(k) or len(x) > p['max_value'] for k, x in v.items()):
                raise Refused(p['message'].format(field=f))
            continue
        if not isinstance(v, str):
            raise Refused(c['message'])
        if c.get('segment'):
            if not _SEG.match(v) or v in ('.', '..'):
                raise Refused(c['message'])
        elif c.get('path'):
            parts = v.strip('/').split('/')
            if not parts[0] or any(not _SEG.match(x) or x in ('.', '..') for x in parts):
                raise Refused(c['message'])
        elif 'pattern' in c:
            if not _rx(c).search(v):
                raise Refused(c['message'])
        elif _rx(c).search(v):
            raise Refused(c['message'])


def source_of(tool, args):
    """The pull plan's name for what a call reads (security/pull_gate/pull_plan.py, SEC-033)."""
    if tool == 'tenant_wql_query':
        import pull_plan as planmod  # the gate's own reading of FROM, so the read's source is the one it checks
        froms = set(planmod.wql_froms(args['query']))
        if len(froms) != 1:
            raise Refused('a WQL read must name exactly one data source in FROM')
        return f'wql:{froms.pop()}'
    if tool == 'tenant_soap_get':
        return f"op:{args['service']}.{args['operation']}"
    if tool == 'tenant_run_report':
        return f"report:{args['report']}"
    return f"rest:{args['service']}/{args['version']}/{args['resource'].strip('/')}"


class Reader:
    """A health runner `call` that reads through an open pull gate. Each distinct query is read once, whole (every
    Workday page), inside `gate.read`, so the pull record counts it; `limit` and `cursor` then page the answer the way
    the live tool does. `covers_for(source)` names the plan fields or tables the read stands for (the gate refuses a
    read outside the plan). Answers are {"total", "rows", "next_cursor"}, rows being the records as Workday sent them."""

    def __init__(self, gate, session, covers_for, as_of=None):
        self.gate, self.session, self.covers_for, self.as_of = gate, session, covers_for, as_of
        self._answers = {}

    def _fetch(self, tool, args, source):
        import connector as cx
        t = self.gate.config['tenant']
        host, name = t['host'], t['name']

        def fetch(gate):
            rows = []
            if tool == 'tenant_wql_query':
                while True:
                    out = gate.request('GET', cx.wql_url(host, name, args['query'].strip(), len(rows)), headers=self.session.headers(gate))
                    if not isinstance(out, dict):
                        raise RuntimeError(f'{source}: the WQL answer is not JSON')
                    got = out.get('data') or []
                    rows += got
                    more = len(rows) < int(out['total']) if 'total' in out else len(got) == cx.WQL_PAGE
                    if not got or not more:
                        return rows
                    if len(rows) >= MAX_ROWS:
                        raise RuntimeError(f'{source}: more than {MAX_ROWS} rows; read it with a bulk pull')
            if tool == 'tenant_run_report':
                url = cx.report_url(host, name, urllib.parse.quote(args['owner'], safe=''), urllib.parse.quote(args['report'], safe=''))
                if args.get('params'):
                    url += '&' + urllib.parse.urlencode(sorted(args['params'].items()))
                out = gate.request('GET', url, headers=self.session.headers(gate))
                if not isinstance(out, dict):
                    raise RuntimeError(f'{source}: the report answer is not JSON (is format=json allowed for it?)')
                return list(out.get('Report_Entry') or [])
            if tool == 'tenant_soap_get':
                if args.get('request_xml') or args.get('version'):
                    raise Refused('the pull path sends no request_xml or version: read it with the connector\'s response_group')
                page = 1
                while True:
                    out = gate.request('POST', cx.soap_url(host, name, args['service']),
                                       body=cx.soap_body(args['operation'], page, as_of=self.as_of),
                                       headers=self.session.headers(gate, {'Content-Type': 'text/xml; charset=utf-8'}))
                    got, total = cx.parse_soap(out, args['operation'])
                    rows += got
                    if page >= total:
                        return rows
                    page += 1
            path = '/'.join(urllib.parse.quote(p, safe='') for p in args['resource'].strip('/').split('/'))
            base = f"https://{host}/ccx/api/{args['service']}/{args['version']}/{name}/{path}"
            while True:
                q = urllib.parse.urlencode(sorted({**(args.get('params') or {}), 'limit': '100', 'offset': str(len(rows))}.items()))
                out = gate.request('GET', f'{base}?{q}', headers=self.session.headers(gate))
                if not isinstance(out, dict):
                    raise RuntimeError(f'{source}: the REST answer is not JSON')
                if not isinstance(out.get('data'), list):
                    return [out]
                rows += out['data']
                done = len(rows) >= int(out['total']) if out.get('total') is not None else len(out['data']) < 100
                if not out['data'] or done:
                    return rows
                if len(rows) >= MAX_ROWS:
                    raise RuntimeError(f'{source}: more than {MAX_ROWS} rows; read it with a bulk pull')
        return fetch

    def __call__(self, tool, args):
        check_read(tool, args)
        q = {k: v for k, v in args.items() if k not in ('limit', 'cursor', 'count')}
        k = json.dumps([tool, q], sort_keys=True)
        if k not in self._answers:
            source = source_of(tool, q)
            self._answers[k] = self.gate.read(source, self.covers_for(source), self._fetch(tool, q, source))
        rows = self._answers[k]
        cur = args.get('cursor')
        m = re.fullmatch(r'r:(\d+)', cur) if isinstance(cur, str) else None
        if cur is not None and not m:
            raise Refused('cursor does not belong to this call')
        start = int(m.group(1)) if m else 0
        lim = args.get('limit')
        end = start + lim if isinstance(lim, int) and not isinstance(lim, bool) and lim > 0 else len(rows)
        return {'total': len(rows), 'rows': rows[start:end], 'next_cursor': f'r:{end}' if end < len(rows) else None}


def health_covers(plan):
    """covers_for for the health packs: the catalog tables (SEC-033) of the plan's health checks that read a source."""
    import pull_plan as planmod
    if not hasattr(planmod, 'load_health'):
        raise RuntimeError('the pull plan does not know the health packs yet (SEC-033)')
    tables = planmod.health_tables()
    by_source = {}
    for checks in planmod.load_health().values():
        for c in checks:
            for s in c['sources']:
                by_source.setdefault(s, set()).update(t for t in tables.get(c['id'], []) if t in plan['tables'])

    def covers_for(source):
        got = sorted(by_source.get(source, ()))
        if not got:
            raise Refused(f'{source}: no table of the plan stands for this read')
        return got
    return covers_for


def open_reader(config, credential, granted, transport, record_key, scan_paths, as_of=None, covers_for=None, today=None, now=None, log=None):
    """Open a pull through the gate (every SEC-020 precondition first) and return (gate, Reader). Use the gate as a
    context manager: leaving it scans for the run's secrets and signs the pull record (gate.record)."""
    import connector as cx
    import pull_gate as gatemod
    g = gatemod.open_pull(config, credential, granted, transport, record_key, scan_paths, today=today, now=now, log=log)
    return g, Reader(g, cx.Session(credential, g.config), covers_for or health_covers(g.plan), as_of)


def rules_module():
    return ('// Generated by `python3 tenant_access/access.py build` from tenant_access/read_rules.json (TH-020). Do not edit.\n'
            'export default ' + json.dumps(RULES, indent=1, sort_keys=True) + ';\n')


def main(argv=None):
    cmd = (argv if argv is not None else sys.argv[1:])[:1]
    if cmd == ['build']:
        RULES_MJS.write_text(rules_module())
        return 0
    if cmd == ['check']:
        if not RULES_MJS.exists() or RULES_MJS.read_text() != rules_module():
            print('tenant_access/read_rules.mjs is stale: run python3 tenant_access/access.py build', file=sys.stderr)
            return 1
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
