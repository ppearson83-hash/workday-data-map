#!/usr/bin/env python3
"""SEC-020: the preconditions every tenant pull meets before its first read.

The assessment connector (ASM-004) calls `open_pull` and reads only through the Gate it returns, as a context
manager. `open_pull` stops the run, before any request leaves, unless:

1. The run configuration holds no secret, and the credential was supplied for this run (environment or caller, held
   in memory), never read from a file we keep.
2. The credential points at the one Workday tenant the configuration pins: the same services host and tenant name.
3. The integration user's security group, as the customer exported it, holds exactly the domains of the plan for the
   chosen packs (pull_plan.py, plus any data source domains the run file names), and nothing but Get and View.
4. The staff notice for exactly this configuration is recorded as issued (pull_notice.py): an issue date on or before
   today, the issuer, and the hash of the text.
5. The extract has a deletion date after today, the customer's record key is present, and the store folder and log
   file to scan afterwards are named.

Then every request is checked again, inside a read: the pinned host only (no userinfo, port, backslash or dot
segments), the token call, a GET on WQL (whose FROM must be the read's data source), RaaS or REST, and a SOAP call only
when its Body holds exactly one Get_ request. Each read must stand for fields in the plan. Leaving the `with` block
scans the store and logs for the run's secrets and signs the pull record (pull_record.py), marked failed if the run failed.
The project's general Workday connector and the live MCP are never used for a pull (RUNBOOK.md).

    python3 security/pull_gate/pull_gate.py check run.json granted.csv     # the preconditions, without reading anything
"""
import base64
import csv
import datetime as dt
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pull_notice as noticemod  # noqa: E402
import pull_plan as planmod  # noqa: E402
import pull_record as recordmod  # noqa: E402
import pull_scan as scanmod  # noqa: E402

SECRET_KEY = re.compile(r'(?i)secret|password|passwd|token|refresh|api_?key|private|credential|bearer')
WORKDAY_HOST = re.compile(r'^[a-z0-9-]+(\.[a-z0-9-]+)*\.(myworkday|workday)\.com$')
# CONN-004: a pull through the read broker (connections/broker.mjs) names no tenant host or name: the tenant is the
# connection's tenant pin (tp_..., a keyed hash) and the host the fixed stand-in 'broker'. Requests are still built
# and checked against that pair; only the broker transport (connector.BrokerTransport) sends them, as broker reads.
BROKER_HOST = 'broker'
BROKER_PIN = re.compile(r'tp_[A-Za-z0-9_-]{22}')   # always fullmatch: '$' would accept a trailing newline
REQUIRED = {'run_id': str, 'packs': list, 'organisation': str, 'contact': str, 'tenant': dict, 'runner': dict,
            'store': dict, 'notice': dict}
ENV = {'host': 'WDPULL_SERVICES_HOST', 'tenant': 'WDPULL_TENANT', 'client_id': 'WDPULL_CLIENT_ID',
       'client_secret': 'WDPULL_CLIENT_SECRET', 'refresh_token': 'WDPULL_REFRESH_TOKEN', 'access_token': 'WDPULL_ACCESS_TOKEN'}


class PullRefused(Exception):
    def __init__(self, reasons):
        self.reasons = reasons if isinstance(reasons, list) else [reasons]
        super().__init__('pull refused: ' + '; '.join(self.reasons))


def load_config(path_or_dict):
    cfg = path_or_dict if isinstance(path_or_dict, dict) else json.loads(Path(path_or_dict).read_text())
    bad = []

    def walk(v, trail):
        if isinstance(v, dict):
            for k, x in v.items():
                if SECRET_KEY.search(k) and k != 'notice_sha256':
                    bad.append(f"{'.'.join(trail + [k])} looks like a secret: supply secrets per run, not in the run file")
                walk(x, trail + [k])
        elif isinstance(v, list):
            for i, x in enumerate(v):
                walk(x, trail + [str(i)])
        elif isinstance(v, str) and any(rx.search(v) for _, rx in scanmod.PATTERNS):
            bad.append(f"{'.'.join(trail)} holds something shaped like a credential")
    walk(cfg, [])
    for k, t in REQUIRED.items():
        if not isinstance(cfg.get(k), t):
            bad.append(f'{k} is required')
    if bad:
        raise PullRefused(bad)
    if not recordmod.RUN.match(cfg['run_id']):
        bad.append('run_id: letters, digits, dot, dash and underscore only')
    t = cfg['tenant']
    if str(t.get('host', '')).lower() == BROKER_HOST:
        if not BROKER_PIN.fullmatch(str(t.get('name', ''))):
            bad.append("tenant.name must be the connection's tenant pin (tp_...) when tenant.host is the read broker")
    elif not WORKDAY_HOST.match(str(t.get('host', '')).lower()):
        bad.append('tenant.host must be a Workday services host (*.workday.com or *.myworkday.com)')
    if not recordmod.NAME.match(str(t.get('name', ''))):
        bad.append('tenant.name is required: a pull is pinned to one named tenant')
    for k in ('role', 'organisation', 'integration_user'):
        if not recordmod.LABEL.match(str(cfg['runner'].get(k, ''))):
            bad.append(f'runner.{k} is required (letters, digits, spaces and . , & ( ) / : - _ only)')
    for k in ('held_at', 'delete_by'):
        if not cfg['store'].get(k):
            bad.append(f'store.{k} is required')
    scope = cfg.get('read_scope', [])
    if not (isinstance(scope, list) and len(scope) <= 12 and all(isinstance(s, str) and 0 < len(s) <= 600 and '\n' not in s
                                                                  for s in scope)):
        bad.append('read_scope, when given, is a short list of one-line sentences saying what the run reads')
    for i, d in enumerate(cfg.get('data_source_domains') or []):
        if not (isinstance(d, dict) and d.get('domain') and planmod.valid_source(str(d.get('source', '')))):
            bad.append(f'data_source_domains[{i}] needs domain and source (wql:<alias>, op:<operation>, report:<name> or rest:<path>)')
    if bad:
        raise PullRefused(bad)
    return cfg


class Credential:
    """Supplied per run, held in memory. repr and str never show the secret parts."""

    def __init__(self, host, tenant, client_id=None, client_secret=None, refresh_token=None, access_token=None, source='caller'):
        self.host, self.tenant, self.client_id, self.source = host, tenant, client_id, source
        self._held = [s for s in (client_secret, refresh_token, access_token) if s]
        self.client_secret, self.refresh_token, self.access_token = client_secret, refresh_token, access_token

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        return cls(**{k: env.get(n) for k, n in ENV.items()}, source='env')

    def add(self, value):
        """A token issued during the run (access token, rotated refresh token) is a secret of the run too."""
        if value and value not in self._held:
            self._held.append(value)

    def secrets(self):
        out = list(self._held)
        if self.client_id and self.client_secret:
            out.append(base64.b64encode(f'{self.client_id}:{self.client_secret}'.encode()).decode())
        return out

    def __repr__(self):
        return f'Credential(host={self.host!r}, tenant={self.tenant!r}, client_id={self.client_id!r}, secrets=<{len(self._held)} held in memory>)'
    __str__ = __repr__


def read_granted(path):
    """The integration user's security group as the customer exported it: a CSV with exactly the columns
    domain,permissions and one row per domain (permissions such as 'Get;View')."""
    with open(path, newline='', encoding='utf-8') as f:
        rd = csv.DictReader(f)
        if rd.fieldnames != ['domain', 'permissions']:
            raise PullRefused(f'the group export must have the columns domain,permissions, not {rd.fieldnames}')
        return [{'domain': (r['domain'] or '').strip(), 'permissions': [p.strip() for p in re.split(r'[;/,+ ]+', r['permissions'] or '') if p.strip()]}
                for r in rd]


def allowed_domains(config, plan):
    srcs = set(plan['sources'])
    extra = {d['domain'] for d in config.get('data_source_domains') or []
             if d['source'] in srcs or 'wql:any' in srcs}
    return {d['domain'] for d in plan['domains']} | extra


def preconditions(config, credential, granted, today, record_key, plan=None):
    """Every reason the pull may not start (an empty list means it may)."""
    reasons = []
    plan = plan or planmod.build_plan(config['packs'])
    t = config['tenant']
    if credential is None or not credential.secrets():
        reasons.append('no credential was supplied for this run')
    else:
        if (credential.host or '').lower() != t['host'].lower():
            reasons.append(f"the credential points at {credential.host!r}, not the configured tenant host {t['host']!r}")
        if credential.tenant != t['name']:
            reasons.append(f"the credential is for tenant {credential.tenant!r}, not {t['name']!r}")
    for d in config.get('data_source_domains') or []:
        if d['source'] not in plan['sources'] and 'wql:any' not in plan['sources']:
            reasons.append(f"data_source_domains: {d['source']} is not a source of the chosen packs")
    allowed = allowed_domains(config, plan)
    if not granted:
        reasons.append("the integration user's security group export is missing or empty, so its domains cannot be checked")
    else:
        names = [g['domain'] for g in granted]
        if any(not n for n in names) or any(not g['permissions'] for g in granted):
            reasons.append('every row of the group export needs a domain and its permissions')
        extra = sorted(set(names) - allowed)
        if extra:
            reasons.append(f"the credential holds {len(extra)} domain(s) outside the plan for {', '.join(plan['packs'])}: {', '.join(extra)}")
        missing = sorted({d['domain'] for d in plan['domains']} - set(names))
        if missing:
            reasons.append(f"the group export lacks {len(missing)} domain(s) of the plan (grant exactly the plan, and export all of it): {', '.join(missing)}")
        writes = sorted(g['domain'] for g in granted if any(p.lower() not in ('get', 'view') for p in g['permissions']))
        if writes:
            reasons.append(f"the credential holds more than Get and View on: {', '.join(writes)}")
    n = config.get('notice') or {}
    expected = noticemod.text_hash(noticemod.render(config, plan))
    if not (n.get('issued_on') and n.get('issuer')):
        reasons.append('the staff notice is not recorded as issued (pull_notice.py issue: the issue date and the issuer)')
    else:
        try:
            if dt.date.fromisoformat(n['issued_on']) > today:
                reasons.append(f"the staff notice is dated {n['issued_on']}, after today")
        except ValueError:
            reasons.append('the staff notice issue date is not a date')
        if n.get('notice_sha256') != expected:
            reasons.append('the staff notice issued is not the one for this configuration: issue it again')
    try:
        if dt.date.fromisoformat(config['store']['delete_by']) <= today:
            reasons.append('the extract deletion date has passed')
    except ValueError:
        reasons.append('store.delete_by is not a date')
    if not record_key or len(record_key) < 32:
        reasons.append("the customer's record key (WDPULL_RECORD_KEY, at least 32 characters) was not supplied")
    return reasons


def open_pull(config, credential, granted, transport, record_key, scan_paths, today=None, now=None, log=None):
    """Check every precondition, then return the Gate the connector reads through (`with open_pull(...) as g:`).
    scan_paths: the store folder and the log file, scanned for the run's secrets before the record is signed.
    Raises PullRefused with every reason, before anything is sent."""
    config = load_config(config)
    today = today or dt.date.today()
    plan = planmod.build_plan(config['packs'])
    reasons = preconditions(config, credential, granted, today, record_key, plan)
    if not scan_paths:
        reasons.append('name the store folder and the log file to scan after the pull')
    if reasons:
        raise PullRefused(reasons)
    return Gate(config, plan, credential, transport, record_key, scan_paths, now=now, log=log)


def soap_op(body):
    """The one operation in a SOAP Body (or a bare request element). Refuses DTDs, several operations and junk."""
    text = body.decode() if isinstance(body, bytes) else str(body or '')
    if re.search(r'<!\s*(DOCTYPE|ENTITY)', text, re.I):
        raise PullRefused('SOAP body with a DTD')
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise PullRefused('SOAP body is not well-formed XML')
    local = lambda e: e.tag.rsplit('}', 1)[-1]
    if local(root) == 'Envelope':
        bodies = [e for e in root if local(e) == 'Body']
        if len(bodies) != 1:
            raise PullRefused('SOAP envelope needs exactly one Body')
        ops = list(bodies[0])
    else:
        ops = [root]
    if len(ops) != 1:
        raise PullRefused('SOAP Body must hold exactly one operation')
    return local(ops[0])




class Gate:
    def __init__(self, config, plan, credential, transport, record_key, scan_paths, now=None, log=None):
        self.config, self.plan, self.cred, self.transport = config, plan, credential, transport
        self._key, self.scan_paths = record_key, list(scan_paths)
        self._now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self.started = self._stamp()
        self.objects, self.closed, self.record, self._reading = [], False, None, None
        self._log = log or (lambda line: print(line, file=sys.stderr))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if not self.closed:
            self.close(status='failed' if exc_type else 'complete')
        return False

    def _stamp(self):
        return self._now().astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def _redact(self, text):
        for s in self.cred.secrets():
            for form in {s, quote(s, safe=''), json.dumps(s)[1:-1]}:
                text = text.replace(form, '[redacted]')
        return text

    def log(self, line):
        """Everything the run logs passes through here, with every secret of the run removed."""
        self._log(self._redact(str(line)))

    def check_request(self, method, url, body=None):
        host, tenant = self.config['tenant']['host'].lower(), self.config['tenant']['name']
        prefix = f'https://{host}/'
        if not url.lower().startswith(prefix) or re.search(r'[\\@#\s]', url):
            raise PullRefused('the request is not on the pinned tenant host')
        u = urlsplit(url)
        if u.username or u.password or u.port not in (None,) or (u.hostname or '').lower() != host:
            raise PullRefused('the request is not on the pinned tenant host')
        path = u.path
        if re.search(r'(^|/)\.\.?(/|$)|%2e|%2f|%5c|//', path, re.I):
            raise PullRefused('dot segments or encoded separators in the path')
        m = method.upper()
        if m == 'POST' and path == f'/ccx/oauth2/{tenant}/token':
            return
        if m == 'GET' and path.startswith(f'/ccx/api/wql/v1/{tenant}/'):
            if path != f'/ccx/api/wql/v1/{tenant}/data':
                raise PullRefused(f'{path} is not the WQL data endpoint')
            src = (self._reading or {}).get('source', '')
            if not src.startswith('wql:'):
                raise PullRefused(f'a WQL request inside the read of {src}')
            qs = parse_qs(u.query, keep_blank_values=True)
            if set(qs) - {'query', 'limit', 'offset'} or len(qs.get('query', [])) != 1:
                raise PullRefused('a WQL request needs exactly one query and only limit and offset beside it')
            q = qs['query'][0]
            if re.search(r'--|/\*|\*/|\\', q):
                raise PullRefused('comments and backslashes are not allowed in a WQL query')
            froms = planmod.WQL_FROM.findall(q)
            bare = len(re.findall(r'(?i)\bfrom\b', re.sub(r'"[^"]*"|\'(?:[^\']|\'\')*\'', '""', q)))
            if froms != planmod.wql_froms(q) or bare != len(froms) or (src != 'wql:any' and {f'wql:{f}' for f in froms} != {src}):
                raise PullRefused(f'the WQL query reads {", ".join(froms) or "nothing"}, not the read source {src}')
            return
        # Each request must be the read's own source (SEC-033), so a domain named for one source covers only that read.
        src = (self._reading or {}).get('source', '')
        kind, _, name = src.partition(':')
        if m == 'GET' and path.startswith(f'/ccx/service/customreport2/{tenant}/'):
            if kind != 'report' or path.rsplit('/', 1)[-1] != name:
                raise PullRefused(f'the report {path.rsplit("/", 1)[-1]} is not the read source {src}')
            return
        rest = re.match(rf'^/ccx/api/([a-zA-Z]+)/(v\d+)/{re.escape(tenant)}/(.+)$', path)
        if m == 'GET' and rest:
            p = '/'.join(rest.groups())
            if kind != 'rest' or p != name:
                raise PullRefused(f'the REST path {p} is not the read source {src}')
            return
        if m == 'POST' and path.startswith(f'/ccx/service/{tenant}/'):
            op = soap_op(body)
            if not re.fullmatch(r'Get_[A-Za-z][A-Za-z_-]*_Request', op):  # some names hold a hyphen (Get_User-Based_...)
                raise PullRefused(f'SOAP {op} is not a Get_ read')
            service, _, oper = name.partition('.')
            if (kind != 'op' or path.split('/')[4:5] != [service] or op.lower() != f'{oper}_request'.lower()):
                raise PullRefused(f'SOAP {path.split("/")[4:5]} {op} is not the read source {src}')
            return
        raise PullRefused(f'{m} {path} is not a read on tenant {tenant}')

    def request(self, method, url, body=None, headers=None):
        if self.closed:
            raise PullRefused('the pull is closed')
        if self._reading is None:
            raise PullRefused('requests go through gate.read, so each one is counted')
        self.check_request(method, url, body)
        out = self.transport(method, url, body=body, headers=headers or {})
        if isinstance(out, dict):
            for k in ('access_token', 'refresh_token'):
                self.cred.add(out.get(k))
        return out

    def read(self, source, covers, fetch):
        """Read one object. source: `wql:<alias>`, `report:<name>` or `op:<operation>`, one the plan allows. covers:
        the catalog fields (`table.column`) this read stands for, all in the plan. fetch(gate) does the requests through
        gate.request and returns the rows. The record keeps the source, the covered fields and the row count only."""
        covers = sorted(set(covers))
        if not covers:
            raise PullRefused(f'{source}: name the plan fields this read stands for')
        tables = set(self.plan['tables'])
        outside = [c for c in covers if c not in self.plan['fields'] and c not in tables]
        if outside:
            raise PullRefused(f"{source}: {', '.join(outside)} are not in the plan for {', '.join(self.plan['packs'])}")
        srcs = set(self.plan['sources'])
        if not (source in srcs or (source.startswith('wql:') and 'wql:any' in srcs)):
            raise PullRefused(f'{source} is not a source the plan allows ({", ".join(sorted(srcs)) or "none"})')
        if not recordmod.NAME.match(source) or not planmod.valid_source(source):
            raise PullRefused(f'{source}: not a source name')
        self._reading = {'source': source}
        try:
            rows = fetch(self)
        finally:
            self._reading = None
        self.objects.append({'object': source.split(':', 1)[1], 'source': source, 'fields': covers, 'rows': len(rows)})
        self.log(f'read {source}: {len(rows)} rows')
        return rows

    def close(self, status='complete'):
        """Scan the store and the logs for the run's secrets, then sign and return the pull record."""
        hits = scanmod.scan(self.scan_paths, known=self.cred.secrets())
        self.closed = True
        if hits:
            raise PullRefused([f'a credential was written to {f}:{n} ({k})' for f, n, k in hits])
        r = self.config['runner']
        self.record = recordmod.sign({
            'run_id': self.config['run_id'], 'status': status, 'started': self.started, 'finished': self._stamp(),
            'who': {'role': r['role'], 'organisation': r['organisation'], 'integration_user': r['integration_user']},
            'tenant': {'host': self.config['tenant']['host'].lower(), 'name': self.config['tenant']['name']},
            'plan_sha256': self.plan['plan_sha256'], 'notice_sha256': self.config['notice']['notice_sha256'],
            'objects': self.objects}, self._key, allowed_fields=set(self.plan['fields']) | set(self.plan['tables']))
        return self.record


def main(argv):
    if len(argv) != 3 or argv[0] != 'check':
        print(__doc__)
        return 2
    try:
        cfg = load_config(argv[1])
        reasons = preconditions(cfg, Credential.from_env(), read_granted(argv[2]), dt.date.today(), os.environ.get('WDPULL_RECORD_KEY'))
    except PullRefused as e:
        reasons = e.reasons
    for r in reasons:
        print(f'REFUSED: {r}')
    print('ready: every precondition holds' if not reasons else f'{len(reasons)} precondition(s) fail')
    return 1 if reasons else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
