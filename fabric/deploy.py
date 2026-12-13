"""Deploy the generated Fabric items and load one staging run, by API only (FAB-002).

    python3 fabric/deploy.py --staging <staging run folder> [--run-id demo-seed] [--skip-publish] [--skip-load]

Steps, each a documented Fabric or Power BI REST call (no portal clicks):
  1. publish the Lakehouse and Notebook with fabric-cicd (parameter.yml swaps in the ids)
  2. upload the staging run to the lakehouse at Files/staging/<run_id>/ (OneLake, ADLS Gen2 DFS API)
  3. run the LoadStaging notebook with run_id (Job Scheduler API) and wait for it: this creates the gold tables
  4. publish the SemanticModel, now that the Delta tables its Direct Lake partitions name exist
  5. refresh the Workforce and Finance semantic models, which for Direct Lake reframes it onto the new Delta versions
Security (FAB-008, SEC-041), checked before anything is loaded and again at the end:
  - workspace roles: no Viewers, no groups, and above Viewer only this service principal and FABRIC_ADMIN_OBJECT_IDS
  - the lakehouse's OneLake data access roles equal fabric/out/onelake_roles.json (none), applied after the lakehouse is
    published and before the upload, then read back again after the model is published
Logs are public: ids are masked or replaced by <id>, and errors print status and error code only.

Environment (GitHub environment `fabric` secrets; Phill adds the values, Claude never sees them):
  FABRIC_TENANT_ID, FABRIC_CLIENT_ID, FABRIC_CLIENT_SECRET   an Entra app (service principal)
  FABRIC_WORKSPACE_ID                                       the workspace, on a trial or F capacity
  FABRIC_ADMIN_OBJECT_IDS                                   comma-separated Entra object ids of the named admins
The service principal must be a Member (or Admin) of the workspace, to manage OneLake security, and a Fabric admin must allow service
principals to call Fabric public APIs. Only synthetic staging runs may be loaded from this public repository (SEC-003).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import base64
import sys
import traceback
from urllib.parse import quote
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FABRIC = 'https://api.fabric.microsoft.com/v1'
POWERBI = 'https://api.powerbi.com/v1.0/myorg'
ONELAKE = 'https://onelake.dfs.fabric.microsoft.com'
LAKEHOUSE, NOTEBOOK = 'WorkdayLakehouse', 'LoadStaging'
MODELS = tuple(p.name.removesuffix('.SemanticModel')   # every semantic model fabric/build.py wrote (FAB-004)
               for p in sorted((ROOT / 'fabric/workspace').glob('*.SemanticModel')))


class Api:
    def __init__(self, cred):
        import requests
        self.cred = cred
        self.s = requests.Session()

    def token(self, scope):
        return self.cred.get_token(scope).token

    def call(self, method, url, scope='https://api.fabric.microsoft.com/.default', ok=(200, 201, 202), **kw):
        extra = kw.pop('headers', {})
        for _ in range(5):
            r = self.s.request(method, url, headers={'Authorization': f'Bearer {self.token(scope)}', **extra},
                               timeout=120, **kw)
            if r.status_code != 429:
                break
            time.sleep(int(r.headers.get('Retry-After', '30')))
        return check_status(method, url, r, ok)


def check_status(method, url, r, ok):
    """The one place a bad status becomes an exit, shared with the test fakes (M5)."""
    if r.status_code not in ok:
        sys.exit(f'{method} {what(url)} -> {r.status_code} {error_code(r)}')
    return r


GUID = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
EMAIL = re.compile(r'[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)+')


def parse_role_groups(text, workspace: Path | None = None):
    """FAB-007: who is in each model role, from the `fabric` environment secret FABRIC_ROLE_GROUPS (group ids and
    addresses identify the tenant, so they are never committed). JSON: {model: {role: {"id": Entra group object id,
    "email": the group's mail address}}}. Unset or empty: no members, as before. Power BI refuses a viewer who gets
    row security from one role and column security from another, so a viewer gets one role per model: one group may
    not be in two roles of the same model (it may be in roles of different models). A role takes at most one group.
    Fails on an unknown model or role, a malformed id or address. Prints nothing that identifies a group."""
    if not (text or '').strip():
        return {}
    workspace = workspace or ROOT / 'fabric/workspace'
    try:
        data = json.loads(text)
    except ValueError:
        sys.exit('FABRIC_ROLE_GROUPS is not valid JSON')
    if not isinstance(data, dict):
        sys.exit('FABRIC_ROLE_GROUPS must be an object of models')
    out = {}
    for model, roles in data.items():
        d = workspace / f'{model}.SemanticModel/definition/roles'
        if not re.fullmatch(r'[A-Za-z]+', str(model)) or not isinstance(roles, dict) or not d.is_dir():
            sys.exit('FABRIC_ROLE_GROUPS names a model that fabric/build.py does not write (key not echoed: the '
                     'secret may hold a mistyped value)')
        seen = {}
        for role, g in roles.items():
            if not re.fullmatch(r'[a-z_]+', str(role)) or not (d / f'{role}.tmdl').exists():
                sys.exit(f'FABRIC_ROLE_GROUPS: {model} has a role key that is not one of its roles (not echoed)')
            raw_id = str(g.get('id') or '') if isinstance(g, dict) else ''
            raw_email = str(g.get('email') or '') if isinstance(g, dict) else ''
            for v in (raw_id, raw_email, raw_id.strip(), raw_email.strip()):
                mask(v)                     # as typed too: logs echo values in the case they were written
            gid, email = raw_id.strip().lower(), raw_email.strip().lower()
            if not GUID.fullmatch(gid) or not EMAIL.fullmatch(email):
                sys.exit(f'FABRIC_ROLE_GROUPS {model}.{role}: give the group object id and its mail address')
            mask(gid)
            mask(email)
            for k in (gid, email):
                if k in seen:
                    sys.exit(f'FABRIC_ROLE_GROUPS: one group is in two roles of {model} ({seen[k]} and {role}); a '
                             'viewer gets one role per model, because Power BI refuses row and column security '
                             'coming from different roles')
                seen[k] = role
            out.setdefault(model, {})[role] = {'id': gid, 'email': email}
    return out


def stage_workspace(groups, dest: Path):
    """A copy of fabric/workspace with each mapped group written as the role's member (TMDL `member '<address>' =
    group`), so the deploy, not the portal, sets role membership. Without groups the committed folder is used as is."""
    src = ROOT / 'fabric/workspace'
    if not groups:
        return src
    import shutil
    shutil.copytree(src, dest)
    for model, roles in groups.items():
        for role, g in roles.items():
            f = dest / f'{model}.SemanticModel/definition/roles/{role}.tmdl'
            text = f.read_text()
            anchor = '\tannotation ClassesVisible'
            if text.count(anchor) != 1:
                sys.exit(f'{model}.{role}: role file has no single annotation line to put the member before')
            f.write_text(text.replace(anchor, f"\tmember '{g['email']}' = group\n\n{anchor}"))
    return dest


def grant_model_read(api, ws, model_id, group_id):
    """FAB-007: the group gets Read on that semantic model only (never Build or Reshare, never the lakehouse).
    Idempotent: a group that already holds exactly Read is left alone, so a rerun adds nothing. A group holding more
    is not downgraded here: check_model_shares fails the deploy on it, and a person removes it in the portal.
    Revoking: take the role out of FABRIC_ROLE_GROUPS and redeploy (the member line goes), then remove the group's
    Read on the model in the portal (Manage permissions); this script never deletes a share."""
    scope = 'https://analysis.windows.net/powerbi/api/.default'
    r = api.call('GET', f'{POWERBI}/groups/{ws}/datasets/{model_id}/users', scope)
    try:
        have = {(u.get('identifier') or '').lower(): u.get('datasetUserAccessRight') for u in r.json()['value']}
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit('semantic model users came back without a value list; refusing to grant')
    if group_id in have:
        return
    api.call('POST', f'{POWERBI}/groups/{ws}/datasets/{model_id}/users', scope,
             json={'identifier': group_id, 'principalType': 'Group', 'datasetUserAccessRight': 'Read'})


def what(url):
    """An API path with every id replaced, safe for public job logs (SEC-003, M4)."""
    return GUID.sub('<id>', url.split('?')[0].replace(FABRIC, '').replace(POWERBI, '').replace(ONELAKE, 'onelake'))


def error_code(r):
    try:
        body = r.json()
    except ValueError:
        return ''
    code = body.get('errorCode') or (body.get('error') or {}).get('code') or ''
    return GUID.sub('<id>', str(code))[:80]


def mask(value):
    """Ask GitHub Actions to mask an id in the rest of the log. Prints nothing useful outside Actions."""
    if value and os.environ.get('GITHUB_ACTIONS') == 'true':
        for part in str(value).splitlines():     # one mask per line: a line break would end the command early
            if part.strip():
                print(f'::add-mask::{part}')


def redact(text):
    return GUID.sub('<id>', str(text))


def redact_logging():
    """Replace every GUID in every log record, whoever logs it (fabric-cicd logs request URLs with item ids, N1)."""
    import logging
    if getattr(logging, '_fabric_redacting', False):
        return
    base = logging.getLogRecordFactory()

    def factory(*a, **kw):
        rec = base(*a, **kw)
        try:
            rec.msg, rec.args = redact(rec.getMessage()), ()
        except Exception:
            rec.msg, rec.args = '<log message withheld>', ()
        if rec.exc_info:  # tracebacks can hold request URLs too
            rec.exc_text = redact(''.join(traceback.format_exception(*rec.exc_info)).rstrip())
            rec.exc_info = None
        if rec.stack_info:
            rec.stack_info = redact(rec.stack_info)
        return rec
    logging.setLogRecordFactory(factory)
    logging._fabric_redacting = True


def parse_admins(raw):
    """FABRIC_ADMIN_OBJECT_IDS: comma-separated Entra object ids, each a GUID (N3)."""
    ids = {x.strip().lower() for x in (raw or '').split(',') if x.strip()}
    bad = [x for x in ids if not GUID.fullmatch(x)]
    if bad:
        sys.exit(f'FABRIC_ADMIN_OBJECT_IDS has {len(bad)} entr(y/ies) that are not object ids')
    if not ids:
        sys.exit('missing environment: FABRIC_ADMIN_OBJECT_IDS (the named admins, a fabric environment secret)')
    return ids


def mask_all_items(api, ws):
    """Mask every item id in the workspace before anything else can print one."""
    for it in get_all(api, f'{FABRIC}/workspaces/{ws}/items'):
        mask(it.get('id'))


def get_all(api, url):
    """Every item of a paged Fabric list. Fails unless each page is a 200 whose value is a list (M1)."""
    items, page = [], url
    while page:
        r = api.call('GET', page, ok=(200,))
        body = r.json()
        if not isinstance(body, dict) or not isinstance(body.get('value'), list):
            sys.exit(f'GET {what(url)} -> 200 without a value list; refusing to treat it as empty')
        items += body['value']
        page = body.get('continuationUri')
        if page and not page.startswith(FABRIC + '/'):
            sys.exit('a continuation link points outside the Fabric API; refusing to send the token there')
    return items


def item_id(api, ws, item_type, name):
    r = api.call('GET', f'{FABRIC}/workspaces/{ws}/items?type={item_type}')
    for it in r.json().get('value', []):
        if it['displayName'] == name:
            mask(it['id'])
            return it['id']
    sys.exit(f'{item_type} {name} not found in the workspace: publish first')


def preflight(api, ws):
    """Say which Fabric setting is missing before fabric-cicd fails with a generic permissions error."""
    r = api.call('GET', f'{FABRIC}/workspaces', ok=(200, 401, 403))
    if r.status_code != 200:
        code = (r.json() if r.headers.get('content-type', '').startswith('application/json') else {}).get('errorCode', '')
        sys.exit(f'Fabric refused the service principal ({r.status_code} {code}). A Fabric admin must turn on '
                 '"Service principals can call Fabric public APIs" (Admin portal > Tenant settings > Developer settings) '
                 'for the whole organization or a security group holding the app; it can take 15 minutes to apply.')
    seen = {w['id']: w for w in r.json().get('value', [])}
    names = {k: w.get('displayName') for k, w in seen.items()}
    if ws not in names:
        sys.exit(f'The service principal can call Fabric but is not a member of the workspace (it sees {len(names)} '
                 'workspaces). Add the app as Contributor or Admin under the workspace\'s Manage access.')
    if not seen[ws].get('capacityId'):
        sys.exit(f'The workspace has no capacity. Assign the trial or an F capacity under Workspace settings > '
                 'License info > Edit.')
    print('preflight ok: the service principal is a member of the workspace, which has a capacity')


def publish(cred, ws, item_types, repo: Path | None = None):
    redact_logging()
    from fabric_cicd import FabricWorkspace, publish_all_items
    try:
        target = FabricWorkspace(workspace_id=ws, repository_directory=str(repo or ROOT / 'fabric/workspace'),
                                 item_type_in_scope=item_types, environment='demo',
                                 token_credential=cred)
        publish_all_items(target)
    except Exception as e:  # fabric-cicd errors carry request URLs with ids
        sys.exit(f'publish of {", ".join(item_types)} failed: {type(e).__name__}: {redact(e)[:300]}')


def upload(api, ws, lh, run: Path, run_id):
    scope = 'https://storage.azure.com/.default'
    files = sorted(p for p in run.rglob('*') if p.is_file())
    for p in files:
        rel = p.relative_to(run).as_posix()
        url = f'{ONELAKE}/{ws}/{lh}/Files/staging/{run_id}/{rel}'
        data = p.read_bytes()
        api.call('PUT', f'{url}?resource=file', scope, ok=(201,))
        if data:
            api.call('PATCH', f'{url}?action=append&position=0', scope, ok=(202,), data=data,
                     headers={'Content-Type': 'application/octet-stream'})
        api.call('PATCH', f'{url}?action=flush&position={len(data)}', scope, ok=(200,))
    print(f'uploaded {len(files)} files to Files/staging/{run_id}/')


def run_notebook(api, ws, nb, run_id, timeout_s=1800):
    body = {'executionData': {'parameters': {'run_id': {'value': run_id, 'type': 'string'}}}}
    r = api.call('POST', f'{FABRIC}/workspaces/{ws}/items/{nb}/jobs/instances?jobType=RunNotebook', ok=(202,), json=body)
    loc = r.headers['Location']
    mask(loc.rstrip('/').split('/')[-1])
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(int(r.headers.get('Retry-After', '20')))
        r = api.call('GET', loc)
        status = r.json().get('status')
        print(f'notebook {status}')
        if status == 'Completed':
            return
        if status in ('Failed', 'Cancelled', 'Deduped'):
            sys.exit(f'notebook {status}: ' + GUID.sub('<id>', json.dumps(r.json().get('failureReason')))[:400])
    sys.exit('notebook did not finish in time')


def refresh_model(api, ws, model):
    scope = 'https://analysis.windows.net/powerbi/api/.default'
    api.call('POST', f'{POWERBI}/groups/{ws}/datasets/{model}/refreshes', scope, ok=(202,), json={'type': 'full'})
    for _ in range(60):
        time.sleep(10)
        r = api.call('GET', f'{POWERBI}/groups/{ws}/datasets/{model}/refreshes?$top=1', scope)
        status = r.json()['value'][0]['status']
        if status == 'Completed':
            print('semantic model refreshed')
            return
        if status == 'Failed':
            sys.exit('refresh failed: ' + GUID.sub('<id>', str(r.json()['value'][0].get('serviceExceptionJson', '')))[:400])
    sys.exit('refresh did not finish in time')


def canonical(roles):
    keep = ('name', 'decisionRules', 'members')
    return sorted(json.dumps({k: r.get(k) for k in keep}, sort_keys=True) for r in roles)


def lock_lakehouse(api, ws, lh, apply=True):
    """Apply the generated OneLake data access roles and prove the whole set matches (FAB-008, SEC-041).

    Fails closed: the PUT must return 200 and the read-back, every page of it, must equal the generated set exactly.
    Managing these roles needs workspace Admin or Member; a Contributor service principal gets 403 here.
    """
    want = json.loads((ROOT / 'fabric/out/onelake_roles.json').read_text())['value']
    url = f'{FABRIC}/workspaces/{ws}/items/{lh}/dataAccessRoles'
    if apply:
        r = api.call('PUT', url, ok=(200, 400, 401, 403, 404), json={'value': want})
        if r.status_code != 200:
            sys.exit(f'OneLake data access roles refused ({r.status_code} {error_code(r)}). The deploy app must be '
                     'workspace Admin or Member, and OneLake security must be on for the lakehouse with its SQL endpoint '
                     "in user identity mode (portal only, see fabric/README.md). Nothing was loaded.")
    got = get_all(api, url)
    if canonical(got) != canonical(want):
        sys.exit(f'OneLake data access roles drifted: {len(got)} role(s) in the lakehouse, {len(want)} generated')
    print(f'lakehouse locked: {len(got)} OneLake data access role(s), as generated')


def token_oid(cred):
    """The service principal's own object id, from its token (no extra API or permission)."""
    tok = cred.get_token('https://api.fabric.microsoft.com/.default').token
    part = tok.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))['oid']


def check_workspace_roles(api, ws, allowed: set, sp_oid: str):
    """SEC-041 rule 4: above Viewer only the deploy service principal and the allow-listed admins; no Viewers and no
    groups at all, since workspace roles override model security and a group hides who is in it. Prints counts only."""
    got = get_all(api, f'{FABRIC}/workspaces/{ws}/roleAssignments')
    if not got:
        sys.exit('workspace role assignments came back empty; refusing to pass an empty read')
    problems = []
    holders = set()
    names = set()  # how the Power BI API names the same principals: UPN for people, app id for apps
    for a in got:
        p = a.get('principal') or {}
        pid, kind, role = (p.get('id') or '').lower() or None, p.get('type'), a.get('role')
        upn = ((p.get('userDetails') or {}).get('userPrincipalName') or '').lower()
        app = ((p.get('servicePrincipalDetails') or {}).get('aadAppId') or '').lower()
        names |= {x for x in (pid, upn, app) if x}
        if not pid or role not in ('Admin', 'Member', 'Contributor', 'Viewer'):
            problems.append('an assignment without a principal id or a known role')
            continue
        holders.add(pid)
        if kind == 'Group':
            problems.append(f'a group holds {role}')
        elif role == 'Viewer':
            problems.append('a principal holds Viewer (readers get item Read on the model, never a workspace role)')
        elif pid == sp_oid and role != 'Member':
            problems.append(f'the deploy service principal holds {role}; it must be exactly Member')
        elif pid != sp_oid and pid not in allowed:
            problems.append(f'a principal outside FABRIC_ADMIN_OBJECT_IDS holds {role}')
    if sp_oid not in holders:
        problems.append('the deploy service principal is not in the list, so the read is incomplete')
    print(f'workspace roles: {len(got)} assignment(s) checked')
    if problems:
        sys.exit('workspace roles fail SEC-041:\n  ' + '\n  '.join(sorted(set(problems))))
    return names


def check_item_access(api, ws, holder_ids: set, reader_id: str | None, reader_groups: dict | None = None):
    """SEC-041 decision A: per-item permissions through the Fabric admin API. Every principal on every item must be
    a checked workspace role holder, except the probe reader, which may hold exactly Read (no ReadData, ReadAll,
    Reshare or Build) on the lakehouse and its SQL endpoint and nothing else, and the FAB-007 role groups
    (reader_groups: model item id -> its group ids), which may hold exactly Read on their own semantic model and
    nothing else. Any other group fails. Fails closed if the admin API is refused. Prints counts only."""
    reader_groups = reader_groups or {}
    items = get_all(api, f'{FABRIC}/workspaces/{ws}/items')
    problems, seen = [], 0
    for it in items:
        # `type` is required for Report, SemanticModel, Dashboard, App and Dataflow (404 EntityNotFound without it)
        url = f'{FABRIC}/admin/workspaces/{ws}/items/{it["id"]}/users?type={quote(str(it.get("type") or ""), safe="")}'
        details, page = [], url
        while page:
            r = api.call('GET', page, ok=(200, 401, 403))
            if r.status_code != 200:
                sys.exit(f'GET {what(url)} -> {r.status_code}: the deploy app needs the tenant setting "Service '
                         'principals can access read-only admin APIs"; refusing to skip the item permission check')
            try:
                body = r.json()
                assert isinstance(body.get('accessDetails'), list)
            except (ValueError, AttributeError, AssertionError):
                sys.exit('item access details came back without a list; refusing to pass')
            details += body['accessDetails']
            nxt, token = body.get('continuationUri'), body.get('continuationToken')
            if nxt and not nxt.startswith(FABRIC + '/'):
                sys.exit('item access continuation points outside the Fabric API; refusing to follow it')
            page = nxt or (f'{url}&continuationToken={quote(str(token), safe="")}' if token else None)
        for d in details:
            seen += 1
            p = d.get('principal') or {}
            pid, kind = (p.get('id') or '').lower(), p.get('type')
            acc = d.get('itemAccessDetails') or {}
            perms = set(acc.get('permissions') or [])
            extra = set(acc.get('additionalPermissions') or [])
            if kind == 'Group':
                if (it.get('type') == 'SemanticModel' and pid in reader_groups.get(it['id'], set())
                        and perms == {'Read'} and not extra):
                    continue
                problems.append(f'a group holds {"/".join(sorted(perms)) or "access"} on a {it.get("type")}')
            elif pid in holder_ids:
                continue
            elif reader_id and pid == reader_id:
                if it.get('type') not in ('Lakehouse', 'SQLEndpoint'):
                    problems.append(f'the probe reader holds access on a {it.get("type")}')
                elif perms != {'Read'} or extra:
                    problems.append(f'the probe reader holds more than Read on a {it.get("type")}')
            else:
                problems.append(f'a principal without a workspace role holds {"/".join(sorted(perms)) or "access"} '
                                f'on a {it.get("type")}')
    print(f'item access: {seen} grant(s) on {len(items)} item(s) checked')
    if problems:
        sys.exit('item permissions fail SEC-041:\n  ' + '\n  '.join(sorted(set(problems))))


def check_model_shares(api, ws, model, role_names: set, groups: set = frozenset()):
    """N6: nobody reaches the semantic model except through a checked workspace role. A direct item share
    (Read, Build, Reshare) would let a person past the workspace check, so any principal on the model that is not
    one of the checked role holders fails. A group fails unless it is one of this model's FAB-007 role groups holding
    Read and nothing more. Prints counts only."""
    scope = 'https://analysis.windows.net/powerbi/api/.default'
    r = api.call('GET', f'{POWERBI}/groups/{ws}/datasets/{model}/users', scope)
    try:
        got = r.json()['value']
        assert isinstance(got, list)
    except (ValueError, KeyError, TypeError, AssertionError):
        sys.exit('semantic model users came back without a value list; refusing to pass')
    problems = []
    for u in got:
        ident = (u.get('identifier') or '').lower()
        kind = u.get('principalType')
        if kind == 'Group':
            if ident in groups and u.get('datasetUserAccessRight') == 'Read':
                continue
            problems.append('a group has access to the semantic model')
        elif not ident or ident not in role_names:
            problems.append(f'a principal without a checked workspace role has {u.get("datasetUserAccessRight") or "access"} on the model')
    print(f'semantic model: {len(got)} principal(s) checked')
    if problems:
        sys.exit('semantic model shares fail SEC-041:\n  ' + '\n  '.join(sorted(set(problems))))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--staging', required=True, type=Path)
    ap.add_argument('--run-id')
    ap.add_argument('--skip-publish', action='store_true')
    ap.add_argument('--skip-load', action='store_true')
    args = ap.parse_args(argv)
    manifest = json.loads((args.staging / 'manifest.json').read_text())
    run_id = args.run_id or manifest['run_id']
    sources = {s['source'] for s in manifest['schemas'].values()}
    sources |= {e['source'] for s in manifest['schemas'].values() for e in s['tables'].values()}
    if not sources or not all(s.startswith('synthetic:') for s in sources):
        sys.exit(f'refusing to load {sources}: this public repo deploys synthetic staging runs only (SEC-003)')
    missing = [k for k in ('FABRIC_TENANT_ID', 'FABRIC_CLIENT_ID', 'FABRIC_CLIENT_SECRET', 'FABRIC_WORKSPACE_ID') if not os.environ.get(k)]
    if missing:
        sys.exit(f'missing environment: {", ".join(missing)}')
    allowed = parse_admins(os.environ.get('FABRIC_ADMIN_OBJECT_IDS'))
    groups = parse_role_groups(os.environ.get('FABRIC_ROLE_GROUPS'))
    redact_logging()
    from azure.identity import ClientSecretCredential
    cred = ClientSecretCredential(os.environ['FABRIC_TENANT_ID'], os.environ['FABRIC_CLIENT_ID'], os.environ['FABRIC_CLIENT_SECRET'])
    ws = os.environ['FABRIC_WORKSPACE_ID']
    mask(ws)
    api = Api(cred)
    preflight(api, ws)
    sp = token_oid(cred).lower()
    mask(sp)
    mask_all_items(api, ws)
    check_workspace_roles(api, ws, allowed, sp)
    if not args.skip_publish:
        publish(cred, ws, ['Lakehouse', 'Notebook'])
    mask_all_items(api, ws)                          # items the publish just created
    lh = item_id(api, ws, 'Lakehouse', LAKEHOUSE)
    lock_lakehouse(api, ws, lh)                      # before any data goes in (M3)
    check_workspace_roles(api, ws, allowed, sp)      # after every step that could touch access
    if not args.skip_load:
        upload(api, ws, lh, args.staging, run_id)
        run_notebook(api, ws, item_id(api, ws, 'Notebook', NOTEBOOK), run_id)
    if not args.skip_publish:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:   # FAB-007: role members written into a copy, never committed
            publish(cred, ws, ['SemanticModel', 'Report'], stage_workspace(groups, Path(tmp) / 'workspace'))
    if not args.skip_load:
        for model in MODELS:
            refresh_model(api, ws, item_id(api, ws, 'SemanticModel', model))
    lock_lakehouse(api, ws, lh, apply=False)         # re-publishing must not have reset it
    names = check_workspace_roles(api, ws, allowed, sp)
    found = get_all(api, f'{FABRIC}/workspaces/{ws}/items?type=SemanticModel')
    models = [it['id'] for it in found]
    if set(groups) - {it.get('displayName') for it in found}:   # before any grant: all or nothing
        sys.exit('a model named in FABRIC_ROLE_GROUPS was not found after publishing')
    model_groups = {}   # model item id -> the FAB-007 group ids allowed Read on it
    for it in found:
        g = groups.get(it.get('displayName'), {})
        model_groups[it['id']] = {x['id'] for x in g.values()}
        for x in g.values():
            grant_model_read(api, ws, it['id'], x['id'])
    if not models:
        sys.exit('no semantic model found after publishing; refusing to skip the share check')
    reader = (os.environ.get('FABRIC_READER_OBJECT_ID') or '').strip().lower() or None
    if reader and not GUID.fullmatch(reader):
        sys.exit('FABRIC_READER_OBJECT_ID must be the reader app\'s object id (a GUID)')
    check_item_access(api, ws, names, reader, model_groups)
    for model in models:  # every model, not just Workforce; a report share grants Read on its model, so it shows here
        check_model_shares(api, ws, model, names, model_groups[model])
    print(f'done: run {run_id} is in the workspace')


def run(argv=None):
    """Entry point: any uncaught error exits with a GUID-redacted message, never a raw traceback."""
    try:
        main(argv)
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        sys.exit(f'deploy failed: {type(e).__name__}: {redact(str(e))}')


if __name__ == '__main__':
    run()
