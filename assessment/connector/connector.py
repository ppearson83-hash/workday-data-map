#!/usr/bin/env python3
"""ASM-004: the read-only tenant connector for an assessment pull.

It pulls only what the chosen check packs need, from one consenting tenant, with the customer's own read-only
integration user, and reads only through security's gate (security/pull_gate, SEC-020). The gate's rules are
security's: this file calls `open_pull` and `gate.read` and never decides them itself.

    python3 assessment/connector/connector.py preview run.json             # what will be read, for the customer, before the pull
    python3 assessment/connector/connector.py reads run.json > reads.json  # the read list to fill in (WQL text, report names)
    python3 assessment/connector/connector.py pull run.json granted.csv reads.json --work DIR [--replay DIR] [--wdcli] [--put]

Reads come in three kinds, as the plan names them:
  wql:<data source>   WQL over REST (GET /ccx/api/wql/v1/<tenant>/data), paged with limit and offset
  report:<name>       a custom report as a service (GET /ccx/service/customreport2/<tenant>/<owner>/<report>?format=json)
  op:<Service>.<op>   a SOAP Get_ operation (one Get_..._Request per call), paged with Response_Filter/Page
Nothing else is built here: no PUT, PATCH or DELETE, no SOAP operation other than Get_, and the gate refuses them
again if anything tried.

The pull is resumable: each page is written to the work folder as it arrives and progress.json records which pages
and which reads are finished, so a rerun after a failure (or an expired token) picks up where it stopped. The work
folder must be a private folder outside the repository (the snapshot store's rule). Secrets come from the
environment of the run (WDPULL_*), or from `wdcli tenant token` with --wdcli, and are held in memory only.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'security' / 'pull_gate'))
sys.path.insert(0, str(ROOT / 'assessment' / 'snapshots'))
import pull_gate as gatemod  # noqa: E402
import pull_plan as planmod  # noqa: E402
import store as storemod  # noqa: E402

SOAP_VERSION = 'v45.1'
WQL_PAGE = 10000          # the WQL API's largest page
SOAP_PAGE = 100           # Response_Filter/Count: Workday's usual page size for Get_ calls
WD = 'urn:com.workday/bsvc'
ENV_EXPIRED = 'The tenant token has expired or was refused (HTTP {code}). Get a new one (wdcli tenant token, or a new ' \
              'refresh token from the customer) and run the same command again: finished pages are kept.'


class TokenExpired(Exception):
    pass


class CannotRead(Exception):
    """A source this connector does not read (not a Get_ operation, or not a tenant source)."""


# ---------------------------------------------------------------- the read list ----------------------------------

def soap_name(source):
    """op:Human_Resources.get_workers -> ('Human_Resources', 'Get_Workers')."""
    service, op = source.split(':', 1)[1].split('.', 1)
    name = '_'.join('-'.join(w[:1].upper() + w[1:] for w in part.split('-')) for part in op.split('_'))
    if not re.fullmatch(r'Get_[A-Za-z][A-Za-z_-]*', name):     # the gate's pattern: some names hold a hyphen
        raise CannotRead(f'{source}: {name} is not a Get_ operation the gate allows, so it is not read')
    return service, name


def source_covers(plan, checks=None, cat=None):
    """For each source of the plan, the plan fields it stands for: the fields of the checks that name that source.
    A source named by no check (it came from another check's op list) covers the fields of the checks that list it."""
    checks = checks or planmod.load_checks()
    cat = cat or planmod.default_catalog()
    by_id = {c['check_id']: c for c in checks}
    allowed = set(plan['fields']) | set(plan['tables'])
    out = {s: set() for s in plan['sources']}
    health = {c['id']: c for cs in planmod.load_health().values() for c in cs}
    htables = planmod.health_tables() if any(cid not in by_id for cid in plan['checks']) else {}
    for cid in plan['checks']:
        if cid not in by_id:   # a tenant health check (SEC-033): its sources stand for the catalog tables it names
            if cid in health and cid not in plan.get('not_read', {}):
                for s in health[cid]['sources']:
                    if s in out:
                        out[s] |= set(htables.get(cid, [])) & allowed
            continue
        c = by_id[cid]
        text = c['data_needed']
        same = re.fullmatch(r'\s*as ([A-Z]+-\d+)\s*', text or '')
        if same and same.group(1) in by_id:
            text = by_id[same.group(1)]['data_needed']
        f, t, _ = planmod.parse_data_needed(text, cat)
        for ref in planmod._refs(c['column_refs']):
            tt, cc = ref.split('.', 1)
            if cat.has(tt, cc):
                f.add((tt, cc))
        items = {f'{a}.{b}' for a, b in f} | (t - {a for a, _ in f})
        for s in set(planmod._refs(c['data_sources'])) | {f'op:{o}' for o in planmod._refs(c['op_ids'])}:
            if s in out:
                out[s] |= items & allowed
    return {s: sorted(v) for s, v in out.items()}


def default_reads(config, plan=None):
    """The read list for a run: one entry per source of the plan, with the fields it stands for. WQL text and report
    names differ per tenant, so those entries are left for the customer to fill in (query, owner, report)."""
    plan = plan or planmod.build_plan(config['packs'])
    covers = source_covers(plan)
    reads = []
    for s in plan['sources']:
        kind = s.split(':', 1)[0]
        r = {'source': s, 'covers': covers.get(s, [])}
        if kind == 'wql':
            if s == 'wql:any':
                continue                      # a placeholder for "any WQL source": the customer adds named ones
            r['query'], r['fields'] = None, []
        elif kind == 'report':
            r['owner'], r['report'] = None, None
        elif kind == 'op':
            try:
                r['service'], r['operation'] = soap_name(s)
            except CannotRead as e:
                r['skip'] = str(e)
        else:
            r['skip'] = f'{s} is not read from the tenant'
        if not r['covers'] and 'skip' not in r:
            r['skip'] = 'no field of the plan comes from this source'
        reads.append(r)
    return {'run_id': config['run_id'], 'plan_sha256': plan['plan_sha256'], 'reads': reads}


def unsourced(plan, reads):
    """Plan fields no read stands for: the catalogue names no source for the checks that need them."""
    covered = set().union(set(), *[set(r['covers']) for r in reads['reads'] if not r.get('skip')])
    return sorted((set(plan['fields']) | set(plan['tables'])) - covered)


def preview(config, reads=None):
    """What the customer sees before the pull: every read, the fields it stands for, and the domains to grant."""
    plan = planmod.build_plan(config['packs'])
    reads = reads or default_reads(config, plan)
    sha = hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()
    lines = [f"# What this pull reads: {', '.join(plan['packs'])}", '', f'Read list sha256 {sha}.', '',
             f"Tenant {config['tenant']['name']} on {config['tenant']['host']}, read by {config['runner']['integration_user']} "
             f"({config['runner']['role']}, {config['runner']['organisation']}). Reads only: Get and View.", '',
             '## Fields, by where they are read from', '']
    for r in reads['reads']:
        if r.get('skip'):
            lines.append(f"- `{r['source']}`: not read ({r['skip']})")
        else:
            extra = f" (WQL fields: {', '.join(r['fields'])})" if r.get('fields') else ''
            if r.get('response_group'):
                extra += f" (response group: {', '.join(k for k, v in sorted(r['response_group'].items()) if v)})"
            lines.append(f"- `{r['source']}`: {', '.join(r['covers'])}{extra}")
    if config.get('read_scope'):      # ASM-025: the run's own statement of its reads, as the staff notice carries it
        lines += ['', '## Exactly what this run reads', ''] + [f'- {s}' for s in config['read_scope']]
    missing = unsourced(plan, reads)
    if missing:
        lines += ['', '## Needed, but no read source is named for them yet, so not read', '']
        lines += [f'- {f}' for f in missing]
    lines += ['', '## Domains the integration user gets (Get and View only)', '']
    lines += [f"- {d['domain']}" for d in plan['domains']]
    if plan['unresolved']:
        lines += ['', '## Not in the catalogue, so not read', '']
        lines += [f'- {k}: {"; ".join(v)}' for k, v in sorted(plan['unresolved'].items())]
    return '\n'.join(lines) + '\n'


WQL_SELECT = re.compile(r'(?is)^\s*select\s+(.*?)\s+from\s+[A-Za-z_][A-Za-z0-9_]*\b')


def wql_fields(query):
    """The SELECT list of a WQL query, as written (no *)."""
    m = WQL_SELECT.match(query or '')
    return [f.strip() for f in m.group(1).split(',')] if m else None


def reads_hash(read, plan_sha):
    keep = {k: read.get(k) for k in ('source', 'covers', 'query', 'fields', 'owner', 'report', 'service', 'operation', 'response_group')}
    return hashlib.sha256(json.dumps([plan_sha, keep], sort_keys=True).encode()).hexdigest()


def check_reads(reads, plan, covers=None):
    """Refuse a read list that does not match the plan before anything is sent. Each read must stand for exactly the
    fields the catalogue gives it (so the pull is what the preview showed), and a WQL query must select exactly the
    WQL fields the read list declares for it."""
    bad = []
    covers = covers if covers is not None else source_covers(plan)
    if reads.get('plan_sha256') != plan['plan_sha256']:
        bad.append('the read list was made for another plan: run `connector.py reads` again')
    seen = set()
    for i, r in enumerate(reads.get('reads', [])):
        s = r.get('source', '')
        if s in seen:
            bad.append(f'{s} is listed twice')
        seen.add(s)
        if r.get('skip'):
            continue
        if s not in covers:
            bad.append(f'{s} is not a source of the plan')
            continue
        if sorted(r.get('covers') or []) != covers[s]:
            bad.append(f'{s}: covers must be exactly the catalogue fields for this source ({", ".join(covers[s])})')
        kind = s.split(':', 1)[0]
        if kind == 'wql' and not r.get('query'):
            bad.append(f'{s}: write the WQL query (SELECT ... FROM {s[4:]})')
        elif kind == 'wql':
            sel = wql_fields(r['query'])
            if sel is None or '*' in sel:
                bad.append(f'{s}: the query must be SELECT <fields> FROM {s[4:]}, naming each field')
            elif sorted(sel) != sorted(r.get('fields') or []):
                bad.append(f'{s}: list the WQL fields the query selects under "fields", so the customer sees them')
        if kind == 'report' and not (r.get('owner') and r.get('report')):
            bad.append(f'{s}: name the report owner and report')
        elif kind == 'report' and r['report'] != s[7:]:
            # The gate allows a report only under its source name (SEC-033), the name the staff notice lists.
            bad.append(f'{s}: the report must be named {s[7:]} in the tenant (the source name the notice lists)')
        if kind == 'op':
            try:
                want = soap_name(s)
            except CannotRead as e:
                bad.append(str(e))
                continue
            if (r.get('service'), r.get('operation')) != want:
                bad.append(f'{s}: service and operation must be {want[0]} and {want[1]}')
        for k in ('owner', 'report'):
            if r.get(k) and not re.fullmatch(r'[A-Za-z0-9_.-]+', r[k]):
                bad.append(f'{s}: {k} may hold letters, digits, dot, dash and underscore only')
    if bad:
        raise gatemod.PullRefused(bad)


# ---------------------------------------------------------------- requests ---------------------------------------

def wql_url(host, tenant, query, offset, limit=WQL_PAGE):
    q = urllib.parse.urlencode({'query': query, 'limit': limit, 'offset': offset})
    return f'https://{host}/ccx/api/wql/v1/{tenant}/data?{q}'


def report_url(host, tenant, owner, report):
    return f'https://{host}/ccx/service/customreport2/{tenant}/{owner}/{report}?format=json'


def soap_url(host, tenant, service):
    return f'https://{host}/ccx/service/{tenant}/{service}/{SOAP_VERSION}'


def soap_body(operation, page, count=SOAP_PAGE, as_of=None, response_group=None):
    """One Get_ request. as_of pins every page to the same moment (kept in progress.json across resumes), and
    response_group (Include_* flags) narrows what Workday returns."""
    asof = (f'<wd:As_Of_Effective_Date>{as_of[:10]}</wd:As_Of_Effective_Date>'
            f'<wd:As_Of_Entry_DateTime>{as_of}</wd:As_Of_Entry_DateTime>') if as_of else ''
    rg = ''.join(f'<wd:{k}>{"true" if v else "false"}</wd:{k}>' for k, v in sorted((response_group or {}).items())
                 if re.fullmatch(r'Include_[A-Za-z_]+', k))
    return (f'<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="{WD}">'
            f'<soapenv:Body><wd:{operation}_Request wd:version="{SOAP_VERSION}">'
            f'<wd:Response_Filter>{asof}<wd:Page>{page}</wd:Page><wd:Count>{count}</wd:Count></wd:Response_Filter>'
            + (f'<wd:Response_Group>{rg}</wd:Response_Group>' if rg else '') +
            f'</wd:{operation}_Request></soapenv:Body></soapenv:Envelope>')


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _flatten(el, prefix=''):
    """An XML element as one flat dict of leaf text; repeated leaves join with ' | '. IDs keep their type."""
    out = {}
    for child in el:
        name = _local(child.tag)
        if name == 'ID':
            name = 'ID_' + next((v for k, v in child.attrib.items() if _local(k) == 'type'), 'id')
        key = f'{prefix}{name}'
        if len(child):
            for k, v in _flatten(child, key + '.').items():
                out[k] = f'{out[k]} | {v}' if k in out else v
        elif (child.text or '').strip():
            v = child.text.strip()
            out[key] = f'{out[key]} | {v}' if key in out else v
    return out


def parse_soap(text, operation):
    """(rows, total_pages) from a Get_ response. A SOAP fault is raised with its text."""
    root = ET.fromstring(text if isinstance(text, str) else text.decode())
    fault = next((e for e in root.iter() if _local(e.tag) == 'Fault'), None)
    if fault is not None:
        msg = next((e.text for e in fault.iter() if _local(e.tag) in ('faultstring', 'Message') and e.text), 'SOAP fault')
        raise RuntimeError(f'{operation}: {msg.strip()[:200]}')
    pages = next((e.text for e in root.iter() if _local(e.tag) == 'Total_Pages'), '1')
    data = next((e for e in root.iter() if _local(e.tag) == 'Response_Data'), None)
    rows = [_flatten(x) for x in (data if data is not None else [])]
    return rows, int(pages or 1)


# ---------------------------------------------------------------- transports -------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to a host the gate never checked, so none is followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError(f'the tenant answered with a redirect (HTTP {code}); redirects are never followed')


def _fault_text(raw):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return ''
    return next((e.text.strip() for e in root.iter() if _local(e.tag) in ('faultstring', 'Message') and (e.text or '').strip()), '')[:200]


class HttpTransport:
    """The real tenant. Only GET and POST leave here (the gate allows the token POST and SOAP Get_ only), and
    redirects are refused."""

    def __init__(self, timeout=120, opener=None):
        self.timeout = timeout
        self.opener = opener or urllib.request.build_opener(_NoRedirect)

    def __call__(self, method, url, body=None, headers=None):
        if method not in ('GET', 'POST'):
            raise gatemod.PullRefused(f'{method} is never sent by the connector')
        if urllib.parse.urlsplit(url).hostname == gatemod.BROKER_HOST:
            raise gatemod.PullRefused('a broker run file reads only through the broker transport')
        data = body.encode() if isinstance(body, str) else body
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        path = urllib.parse.urlsplit(url).path
        token_call = path.endswith('/token')
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                raw, ctype = r.read(), r.headers.get('Content-Type', '')
        except urllib.error.HTTPError as e:
            raw = e.read() if hasattr(e, 'read') else b''
            if token_call and e.code in (400, 401):
                raise TokenExpired('The tenant refused the refresh token (it has expired or was revoked). Ask the customer '
                                   'for a new one and run the same command again: finished pages are kept.') from None
            if e.code == 401:
                raise TokenExpired(ENV_EXPIRED.format(code=e.code)) from None
            if e.code == 403:
                raise gatemod.PullRefused(f'{method} {path}: HTTP 403, the integration user lacks a permission this read needs '
                                          '(check the group against the plan)') from None
            fault = _fault_text(raw) if e.code == 500 else ''
            if re.search(r'(?i)invalid.*(token|session)|expired|not authori[sz]ed', fault):
                raise TokenExpired(ENV_EXPIRED.format(code=e.code)) from None
            raise RuntimeError(f'{method} {path}: HTTP {e.code}' + (f' ({fault})' if fault else '')) from None
        except urllib.error.URLError as e:
            raise RuntimeError(f'{method} {path}: the tenant could not be reached ({e.reason})') from None
        if 'json' in ctype:
            try:
                return json.loads(raw)
            except ValueError:
                raise RuntimeError(f'{method} {path}: the tenant sent JSON that does not parse') from None
        return raw.decode('utf-8', 'replace')


def replay_key(method, url, body=None):
    u = urllib.parse.urlsplit(url)
    b = body.decode() if isinstance(body, bytes) else (body or '')
    return hashlib.sha256(f'{method} {u.path}?{u.query}\n{b}'.encode()).hexdigest()[:24]


class ReplayTransport:
    """A recorded payload set: <dir>/<replay_key>.json or .xml per request, written by RecordingTransport or by hand.
    A request with no recording fails loudly, so a replay never goes to a tenant. `expired=True` answers every
    request like a tenant whose token has lapsed."""

    def __init__(self, folder, expired=False):
        self.folder, self.expired, self.requests = Path(folder), expired, []

    def __call__(self, method, url, body=None, headers=None):
        self.requests.append((method, url))
        if self.expired:
            raise TokenExpired(ENV_EXPIRED.format(code=401))
        if urllib.parse.urlsplit(url).path.endswith('/token'):
            return {'access_token': 'replay-token', 'token_type': 'Bearer'}
        k = replay_key(method, url, body)
        for ext, load in (('.json', lambda p: json.loads(p.read_text())), ('.xml', lambda p: p.read_text())):
            p = self.folder / (k + ext)
            if p.exists():
                return load(p)
        raise RuntimeError(f'no recording for {method} {urllib.parse.urlsplit(url).path} ({k})')


def _private_write(p, text):
    """Write a file readable only by its owner from the first byte."""
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(text)


class RecordingTransport:
    """Wraps the real transport and keeps each response in a private folder, to replay later. Token responses are
    never kept. The folder follows the snapshot store's rules (outside the repository, 0700), is scanned for the run's
    secrets with the rest, and holds tenant data: delete it by the run file's delete_by date."""

    def __init__(self, inner, folder):
        self.inner, self.folder = inner, storemod.root(folder)

    def __call__(self, method, url, body=None, headers=None):
        out = self.inner(method, url, body=body, headers=headers)
        if not urllib.parse.urlsplit(url).path.endswith('/token'):
            k = replay_key(method, url, body)
            p = self.folder / (k + ('.json' if isinstance(out, (dict, list)) else '.xml'))
            _private_write(p, json.dumps(out) if isinstance(out, (dict, list)) else out)
        return out


class BrokerTransport:
    """CONN-004: sends the gate's checked requests as calls to the read broker (connections/broker.mjs), so the run
    holds no Workday token. The run file names the tenant as host 'broker' and the connection's tenant pin
    (pull_gate.BROKER_HOST); every request has already passed gate.check_request against that pair, with its read
    source, before it reaches this. It then refuses anything but GET on the WQL data endpoint and GET of a custom
    report owned by the connection's report owner: no token call, no SOAP, no other path. Only the broker's fixed
    error codes and HTTP statuses come back, never Workday's text.

    A gated WQL page (up to WQL_PAGE rows) may be larger than the broker passes in one call (5 MB): it is read as
    several broker calls over the same query and offsets inside the gated window, and returned as one page."""

    OWNER = '{{tenant:report_owner}}'
    SUB_PAGE = 2000

    def __init__(self, broker, pin):
        if not gatemod.BROKER_PIN.fullmatch(str(pin)):
            raise gatemod.PullRefused('the broker transport needs the connection\'s tenant pin (tp_...)')
        self.b, self.pin, self.requests = broker, pin, []

    def _read(self, tool, args):
        if str(ROOT) not in sys.path:
            sys.path.append(str(ROOT))
        from tenant_access.broker import BrokerError, BrokerStop
        try:
            return self.b.read_json(tool, args)
        except BrokerStop:
            raise gatemod.PullRefused('the read broker refused this job (HTTP 401 or 403): check the connection, its '
                                      'jobs and the tenant pin on /connections') from None
        except BrokerError as e:
            raise RuntimeError(f'GET broker:{tool}: broker HTTP {e.status} {e.code}') from None

    def __call__(self, method, url, body=None, headers=None):
        u = urllib.parse.urlsplit(url)
        self.requests.append((method, u.path))
        if method != 'GET' or u.scheme != 'https' or u.hostname != gatemod.BROKER_HOST or u.port or u.username or body:
            raise gatemod.PullRefused(f'{method} {u.path} is never sent through the read broker')
        q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
        if u.path == f'/ccx/api/wql/v1/{self.pin}/data':
            if set(q) != {'query', 'limit', 'offset'} or any(len(v) != 1 for v in q.values()):
                raise gatemod.PullRefused('a broker WQL read needs exactly query, limit and offset')
            query, limit, offset = q['query'][0], int(q['limit'][0]), int(q['offset'][0])
            rows, total, got, page = [], None, 0, min(self.SUB_PAGE, limit)
            while got < limit:
                want = min(page, limit - got)
                try:
                    j = self._read('wql_data', {'query': query, 'limit': want, 'offset': offset + got})
                except RuntimeError as e:
                    if 'too_large' in str(e) and page > 50:
                        page //= 2
                        continue
                    raise
                data = j.get('data') or []
                total = j.get('total', total)
                rows += data
                got += len(data)
                if len(data) < want or (total is not None and offset + got >= int(total)):
                    break
            return {'total': total, 'data': rows} if total is not None else {'data': rows}
        m = re.fullmatch(rf'/ccx/service/customreport2/{re.escape(self.pin)}/([^/]+)/([A-Za-z0-9_$~-]{{1,120}})', u.path)
        if m:
            if urllib.parse.unquote(m[1]) != self.OWNER or q.get('format') != ['json'] or set(q) != {'format'}:
                raise gatemod.PullRefused('a broker report read names the connection\'s report owner placeholder only, '
                                          'with no prompts')
            return self._read('report_data', {'owner': self.OWNER, 'report': m[2]})
        raise gatemod.PullRefused(f'{method} {u.path} is never sent through the read broker')


def wdcli_token(run=subprocess.run):
    """A short-lived token from the Workday Developer CLI (`wdcli tenant token`), held in memory only."""
    try:
        r = run(['wdcli', 'tenant', 'token'], capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        raise gatemod.PullRefused('wdcli is not installed: install the Workday Developer CLI or supply WDPULL_* instead') from None
    if r.returncode != 0:
        raise gatemod.PullRefused('wdcli tenant token failed: sign in with wdcli first (its message is not shown here, as it may hold the token)')
    out = (r.stdout or '').strip()
    try:
        d = json.loads(out)
        out = (d.get('access_token') or d.get('token') or '') if isinstance(d, dict) else ''
    except ValueError:
        pass
    if not re.fullmatch(r'[A-Za-z0-9._~+/=-]{16,}', out or ''):
        raise gatemod.PullRefused('wdcli tenant token did not print a token')
    return out


# ---------------------------------------------------------------- the pull ---------------------------------------

class Session:
    """Adds the bearer token to every read request. Without an access token it gets one with the customer's API
    client and refresh token, which must all be present."""

    def __init__(self, cred, config):
        self.cred, self.config, self.token = cred, config, cred.access_token
        if not self.token and not (cred.client_id and cred.client_secret and cred.refresh_token):
            raise gatemod.PullRefused('supply WDPULL_ACCESS_TOKEN (or --wdcli), or all of WDPULL_CLIENT_ID, '
                                      'WDPULL_CLIENT_SECRET and WDPULL_REFRESH_TOKEN')

    def headers(self, gate, extra=None):
        if not self.token:
            t = self.config['tenant']
            basic = base64.b64encode(f'{self.cred.client_id}:{self.cred.client_secret}'.encode()).decode()
            body = urllib.parse.urlencode({'grant_type': 'refresh_token', 'refresh_token': self.cred.refresh_token})
            out = gate.request('POST', f"https://{t['host']}/ccx/oauth2/{t['name']}/token", body=body,
                               headers={'Authorization': 'Basic ' + basic, 'Content-Type': 'application/x-www-form-urlencoded'})
            self.token = out.get('access_token') if isinstance(out, dict) else None
            if not self.token:
                raise TokenExpired('The tenant did not issue a token for this refresh token: ask the customer for a new one.')
        return {'Authorization': f'Bearer {self.token}', **(extra or {})}


def _obj_dir(work, source):
    tag = hashlib.sha256(source.encode()).hexdigest()[:8]
    return work / (re.sub(r'[^A-Za-z0-9_.-]+', '_', source)[:80] + '-' + tag)


def _write(p, data):
    tmp = p.with_name(p.name + '.tmp')
    _private_write(tmp, json.dumps(data, sort_keys=True))
    tmp.replace(p)


def _fetch_pages(gate, sess, read, work, progress, save):
    """Fetch every page of one read (skipping pages already on disk for this same read) and return its rows."""
    s, t = read['source'], gate.config['tenant']
    d = _obj_dir(work, s)
    st = progress['reads'].get(s)
    h = reads_hash(read, gate.plan['plan_sha256'])
    if not st or st.get('hash') != h:                  # new, or the read changed since: start it again
        shutil.rmtree(d, ignore_errors=True)
        st = progress['reads'][s] = {'status': 'started', 'pages': 0, 'hash': h}
        save()
    d.mkdir(mode=0o700, exist_ok=True)
    kind, page, rows = s.split(':', 1)[0], 1, []
    while True:
        p = d / f'page-{page:05d}.json'
        if not p.exists():
            if kind == 'wql':
                out = gate.request('GET', wql_url(t['host'], t['name'], read['query'], (page - 1) * WQL_PAGE), headers=sess.headers(gate))
                if not isinstance(out, dict):
                    raise RuntimeError(f'{s}: the WQL answer is not JSON')
                got = out.get('data', [])
                more = (page * WQL_PAGE) < int(out['total']) if 'total' in out else len(got) == WQL_PAGE
                total = None
            elif kind == 'report':
                out = gate.request('GET', report_url(t['host'], t['name'], read['owner'], read['report']), headers=sess.headers(gate))
                if not isinstance(out, dict):
                    raise RuntimeError(f'{s}: the report answer is not JSON (is format=json allowed for it?)')
                got, more, total = out.get('Report_Entry', []), False, None
            else:
                out = gate.request('POST', soap_url(t['host'], t['name'], read['service']),
                                   body=soap_body(read['operation'], page, as_of=progress['as_of'], response_group=read.get('response_group')),
                                   headers=sess.headers(gate, {'Content-Type': 'text/xml; charset=utf-8'}))
                got, total = parse_soap(out, read['operation'])
                if st.get('total_pages') not in (None, total):
                    raise RuntimeError(f"{s}: the page count changed from {st['total_pages']} to {total} since the pull started; "
                                       'delete this read from progress.json to start it again')
                st['total_pages'] = total
                more = page < total
            _write(p, {'rows': got, 'more': more})
            st['pages'] = page
            save()
        else:
            saved = json.loads(p.read_text())
            got, more = saved['rows'], saved['more']
        rows += got
        if not more:
            break
        page += 1
    for extra in d.glob('page-*.json'):                # a leftover page past the end is not part of this read
        if int(extra.stem.split('-')[1]) > page:
            extra.unlink()
    return rows


def pull(config, credential, granted, reads, transport, work, record_key, log_path, today=None, now=None, extra_scan=()):
    """Run the reads through the gate into `work`. Returns (record, progress). Raises TokenExpired (with the record
    of a failed run written) when the token lapses, so the same command resumes."""
    config = gatemod.load_config(config)
    plan = planmod.build_plan(config['packs'])
    check_reads(reads, plan)
    sess = Session(credential, config)
    work = storemod.root(work)
    log_path = Path(log_path)
    prog_path = work / 'progress.json'
    progress = json.loads(prog_path.read_text()) if prog_path.exists() else {
        'run_id': config['run_id'], 'reads': {}, 'as_of': (now or (lambda: dt.datetime.now(dt.timezone.utc)))().strftime('%Y-%m-%dT%H:%M:%SZ')}
    if progress.get('run_id') != config['run_id']:
        raise gatemod.PullRefused(f"{work} holds run {progress.get('run_id')}, not {config['run_id']}: use an empty folder")
    progress['reads_sha256'] = hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()
    listed = {r['source'] for r in reads['reads']}
    for s in [s for s in progress['reads'] if s not in listed]:        # a read dropped from the list leaves no data behind
        shutil.rmtree(_obj_dir(work, s), ignore_errors=True)
        del progress['reads'][s]

    def save():
        _write(prog_path, progress)

    g = None
    log_file = open(log_path, 'a', encoding='utf-8')
    try:
        os.chmod(log_path, 0o600)

        def log(line):
            log_file.write(line + '\n')
            log_file.flush()
        g = gatemod.open_pull(config, credential, granted, transport, record_key,
                              scan_paths=[str(work), str(log_path), *map(str, extra_scan)], today=today, now=now, log=log)
        with g:
            for r in reads['reads']:
                if r.get('skip'):
                    shutil.rmtree(_obj_dir(work, r['source']), ignore_errors=True)
                    progress['reads'][r['source']] = {'status': 'skipped', 'reason': r['skip']}
                    save()
                    continue
                rows = g.read(r['source'], r['covers'], lambda gate, r=r: _fetch_pages(gate, sess, r, work, progress, save))
                progress['reads'][r['source']].update(status='complete', rows=len(rows))
                save()
                g.log(f"{r['source']}: complete, {len(rows)} rows")
    finally:
        log_file.close()
        if g is not None and g.record:
            name = 'pull_record.json' if g.record['status'] == 'complete' else \
                f"pull_record.failed-{g.record['finished'].replace(':', '')}.json"
            _write(work / name, g.record)
    return g.record, progress


def write_extract(reads, work, out):
    """One JSONL file per complete read, from the pages in the work folder, into `out` (made new, 0700). Returns the
    files written, in read-list order."""
    work, out = Path(work), Path(out)
    progress = json.loads((work / 'progress.json').read_text())
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(mode=0o700, parents=True)
    files = []
    for r in reads['reads']:
        st = progress['reads'].get(r['source'], {})
        if st.get('status') != 'complete':
            continue
        d = _obj_dir(work, r['source'])
        p = out / f'{d.name}.jsonl'
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            for n in range(1, st['pages'] + 1):
                for row in json.loads((d / f'page-{n:05d}.json').read_text())['rows']:
                    f.write(json.dumps(row, sort_keys=True) + '\n')
        files.append(p)
    return files


def extract_name(source):
    """The extract file name of a read (write_extract), so a later step finds a source's rows."""
    return _obj_dir(Path('.'), source).name + '.jsonl'


def put_snapshot(config, reads, work, store_root=None, remove_work=True):
    """Put the finished extract (one JSONL per complete read, progress and the signed record) into the private
    snapshot store, frozen until the run file's deletion date, then delete the work folder."""
    work = Path(work)
    if not (work / 'pull_record.json').exists():
        raise storemod.StoreError('the pull has not finished: run it again until it completes')
    files = write_extract(reads, work, work / 'extract')
    files += [work / 'progress.json', work / 'pull_record.json']
    days = (dt.date.fromisoformat(config['store']['delete_by']) - storemod._today()).days
    m = storemod.put(storemod.root(store_root), config['run_id'], files, days=max(days, 1), freeze_now=True,
                     note='tenant pull (ASM-004)')
    if remove_work:
        shutil.rmtree(work, ignore_errors=True)
    return m


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p1 = sub.add_parser('preview'); p1.add_argument('run'); p1.add_argument('reads', nargs='?')
    p2 = sub.add_parser('reads'); p2.add_argument('run')
    p3 = sub.add_parser('pull')
    for a in ('run', 'granted', 'reads'):
        p3.add_argument(a)
    p3.add_argument('--work', required=True, help='private folder outside the repository; reuse it to resume')
    p3.add_argument('--replay', help='a recorded payload folder instead of the tenant')
    p3.add_argument('--record-to', help='also keep each response in this private folder, to replay later')
    p3.add_argument('--wdcli', action='store_true', help='take a short-lived token from `wdcli tenant token`')
    p3.add_argument('--put', action='store_true', help='put the finished extract in the snapshot store (WDMAP_SNAPSHOT_DIR)')
    a = ap.parse_args(argv)
    try:
        cfg = gatemod.load_config(a.run)
        if a.cmd == 'reads':
            print(json.dumps(default_reads(cfg), indent=1))
            return 0
        if a.cmd == 'preview':
            print(preview(cfg, json.loads(Path(a.reads).read_text()) if a.reads else None), end='')
            return 0
        cred = gatemod.Credential.from_env()
        if a.wdcli:
            cred.access_token = wdcli_token()
            cred.add(cred.access_token)
        transport = ReplayTransport(a.replay) if a.replay else HttpTransport()
        if a.record_to:
            transport = RecordingTransport(transport, a.record_to)
        work = storemod.root(a.work)
        reads = json.loads(Path(a.reads).read_text())
        record, progress = pull(cfg, cred, gatemod.read_granted(a.granted), reads, transport, work,
                                os.environ.get('WDPULL_RECORD_KEY'), work.parent / f'{work.name}.log',
                                extra_scan=[transport.folder] if a.record_to else ())
        for s, st in progress['reads'].items():
            print(f"{s}\t{st['status']}\t{st.get('rows', st.get('reason', ''))}")
        print(f"record: {work / 'pull_record.json'} ({record['status']})")
        if a.put:
            m = put_snapshot(cfg, reads, work)
            print(f"snapshot: {m['id']} (the work folder was deleted)")
        return 0
    except TokenExpired as e:
        print(f'STOPPED: {e}', file=sys.stderr)
        return 3
    except (gatemod.PullRefused, storemod.StoreError, CannotRead) as e:
        for r in getattr(e, 'reasons', [str(e)]):
            print(f'REFUSED: {r}', file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, OSError) as e:
        print(f'FAILED: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
