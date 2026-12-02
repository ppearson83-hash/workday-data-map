"""Deploy the generated Fabric items and load one staging run, by API only (FAB-002).

    python3 fabric/deploy.py --staging <staging run folder> [--run-id demo-seed] [--skip-publish] [--skip-load]

Steps, each a documented Fabric or Power BI REST call (no portal clicks):
  1. publish the Lakehouse and Notebook with fabric-cicd (parameter.yml swaps in the ids)
  2. upload the staging run to the lakehouse at Files/staging/<run_id>/ (OneLake, ADLS Gen2 DFS API)
  3. run the LoadStaging notebook with run_id (Job Scheduler API) and wait for it: this creates the gold tables
  4. publish the SemanticModel, now that the Delta tables its Direct Lake partitions name exist
  5. refresh the Workforce semantic model, which for Direct Lake reframes it onto the new Delta versions
  6. lock the lakehouse (FAB-008, SEC-041): apply fabric/out/onelake_roles.json (no roles, so no Viewer reads OneLake
     directly), read the roles back, and check that only the service principal and the admins named in
     FABRIC_ADMIN_COUNT hold a workspace role above Viewer

Environment (GitHub environment `fabric`; Phill adds the values, Claude never sees them):
  FABRIC_TENANT_ID, FABRIC_CLIENT_ID, FABRIC_CLIENT_SECRET   an Entra app (service principal)
  FABRIC_WORKSPACE_ID                                       the workspace, on a trial or F capacity
The service principal must be a Contributor (or Admin) of the workspace, and a Fabric admin must allow service
principals to call Fabric public APIs. Only synthetic staging runs may be loaded from this public repository (SEC-003).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FABRIC = 'https://api.fabric.microsoft.com/v1'
POWERBI = 'https://api.powerbi.com/v1.0/myorg'
ONELAKE = 'https://onelake.dfs.fabric.microsoft.com'
LAKEHOUSE, NOTEBOOK, MODEL = 'WorkdayLakehouse', 'LoadStaging', 'Workforce'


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
        if r.status_code not in ok:
            sys.exit(f'{method} {url.split("?")[0]} -> {r.status_code}: {r.text[:500]}')
        return r


def item_id(api, ws, item_type, name):
    r = api.call('GET', f'{FABRIC}/workspaces/{ws}/items?type={item_type}')
    for it in r.json().get('value', []):
        if it['displayName'] == name:
            return it['id']
    sys.exit(f'{item_type} {name} not found in workspace {ws}: publish first')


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
        sys.exit(f'The service principal can call Fabric but is not a member of workspace {ws} (it sees {len(names)} '
                 'workspaces). Add the app as Contributor or Admin under the workspace\'s Manage access.')
    if not seen[ws].get('capacityId'):
        sys.exit(f'Workspace "{names[ws]}" has no capacity. Assign the trial or an F capacity under Workspace settings > '
                 'License info > Edit.')
    print(f'preflight ok: service principal is a member of workspace "{names[ws]}", which has a capacity')


def publish(cred, ws, item_types):
    from fabric_cicd import FabricWorkspace, publish_all_items
    target = FabricWorkspace(workspace_id=ws, repository_directory=str(ROOT / 'fabric/workspace'),
                             item_type_in_scope=item_types, environment='demo',
                             token_credential=cred)
    publish_all_items(target)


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
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(int(r.headers.get('Retry-After', '20')))
        r = api.call('GET', loc)
        status = r.json().get('status')
        print(f'notebook {status}')
        if status == 'Completed':
            return
        if status in ('Failed', 'Cancelled', 'Deduped'):
            sys.exit(f'notebook {status}: {json.dumps(r.json().get("failureReason"))[:800]}')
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
            sys.exit(f'refresh failed: {r.json()["value"][0].get("serviceExceptionJson", "")[:800]}')
    sys.exit('refresh did not finish in time')


def lock_lakehouse(api, ws, lh):
    """Apply the generated OneLake data access roles and prove they hold (FAB-008)."""
    want = json.loads((ROOT / 'fabric/out/onelake_roles.json').read_text())
    url = f'{FABRIC}/workspaces/{ws}/items/{lh}/dataAccessRoles'
    r = api.call('PUT', url, ok=(200, 400, 403, 404), json=want)
    if r.status_code != 200:
        sys.exit(f'OneLake data access roles refused ({r.status_code}): {r.text[:300]}\n'
                 'OneLake security must be switched on for WorkdayLakehouse once (portal only, no API): open the '
                 'lakehouse, Manage OneLake security (preview), and confirm. Then rerun the deploy.')
    got = api.call('GET', url).json().get('value', [])
    names = sorted(x.get('name', '?') for x in got)
    if names != sorted(x['name'] for x in want['value']):
        sys.exit(f'OneLake data access roles are {names} after the update, expected {[x["name"] for x in want["value"]]}')
    print(f'lakehouse locked: OneLake data access roles {names or "none"} (no Viewer reads bronze, silver or gold directly)')


def check_workspace_roles(api, ws, admins: int):
    """SEC-041 rule 4: above Viewer only the deploy service principal and the named admins. Prints counts, never ids."""
    r = api.call('GET', f'{FABRIC}/workspaces/{ws}/roleAssignments')
    held = [a for a in r.json().get('value', []) if a.get('role') in ('Admin', 'Member', 'Contributor')]
    viewers = sum(1 for a in r.json().get('value', []) if a.get('role') == 'Viewer')
    print(f'workspace roles: {len(held)} above Viewer, {viewers} Viewer')
    if len(held) > admins + 1:
        sys.exit(f'{len(held)} principals hold Admin, Member or Contributor; the limit is the service principal plus '
                 f'{admins} named admins (fabric/README.md). Move the rest to Viewer: workspace roles override model RLS.')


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
    from azure.identity import ClientSecretCredential
    cred = ClientSecretCredential(os.environ['FABRIC_TENANT_ID'], os.environ['FABRIC_CLIENT_ID'], os.environ['FABRIC_CLIENT_SECRET'])
    ws = os.environ['FABRIC_WORKSPACE_ID']
    api = Api(cred)
    preflight(api, ws)
    if not args.skip_publish:
        publish(cred, ws, ['Lakehouse', 'Notebook'])
    if not args.skip_load:
        upload(api, ws, item_id(api, ws, 'Lakehouse', LAKEHOUSE), args.staging, run_id)
        run_notebook(api, ws, item_id(api, ws, 'Notebook', NOTEBOOK), run_id)
    if not args.skip_publish:
        publish(cred, ws, ['SemanticModel'])
    if not args.skip_load:
        refresh_model(api, ws, item_id(api, ws, 'SemanticModel', MODEL))
    lock_lakehouse(api, ws, item_id(api, ws, 'Lakehouse', LAKEHOUSE))
    check_workspace_roles(api, ws, int(os.environ.get('FABRIC_ADMIN_COUNT', '1')))
    print(f'done: run {run_id} is in the workspace')


if __name__ == '__main__':
    main()
