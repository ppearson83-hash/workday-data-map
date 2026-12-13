#!/usr/bin/env python3
"""ASM-023: one gated pull from the Workday demo tenant, run by stage 2 of the pull workflow (assessment-pull.yml).

    python3 assessment/connector/demo_pull.py <request.json> <out_dir>

The request (assessment/pull_requests/NNNN-*.json, handed over as data and checked by .github/scripts/handoff.py)
names a run file template on main (demo/<template>.json). This fills in what a template may not hold, meets every
precondition of security's gate (security/pull_gate, SEC-020) and pulls through the connector (connector.py, ASM-004).
A template of kind "events" (ASM-025) reads one event table's WQL source instead of the worker extract, selecting
only the mapped fields that stand for a field of the plan, and is shaped and run by run_events.py:

1. The tenant host and name come from the tenant-write secrets, the same way capture/bulk.py reads them, and are
   given to the gate as its WDPULL_* credential. They are held in this process only and masked in the job log.
2. granted.csv is written from the plan (pull_plan.py). ON THE DEMO TENANT THE GRANT IS ASSERTED, NOT EXPORTED: the
   demo API client is not an integration user with a security group built for this plan, so there is nothing to
   export, and the tenant holds dummy data only. A customer exports their group's domains from their own tenant
   (RUNBOOK.md step 3) and the gate compares the two; that comparison proves nothing here and the file says so.
3. The staff notice is rendered and recorded as issued today by "Project owner (demo tenant)". No staff exist to
   send it to; the text is kept with the pull.
4. A record key is made for this run only and kept with the pull, inside the sealed artifact, so the record can be
   verified later. A customer makes and keeps their own key and never hands it over (RUNBOOK.md step 6).

CONN-004: a request that names a connection and its tenant pin (both public values, shown on /connections) pulls
through the read broker instead: the job runs in environment tenant-read with no Workday secret, the run file names
the tenant as host "broker" and the pin, and every request the gate passes is sent as one broker read
(connector.BrokerTransport), which the Worker makes with the connection's sealed service-account credentials. The gate,
the plan, the notice and the signed record are unchanged; no token call is made. A request without them uses the
tenant-write secrets as before, and neither route falls back to the other.

Only reads leave here: the connector sends the token call and GET on the WQL data endpoint, and the gate checks each
request again. Everything written goes to <out_dir>, which the workflow seals before upload. The job log is public:
this prints step names and file names, never a host, a tenant name, a row count or a value read.
"""
import csv
import datetime as dt
import json
import os
import re
import secrets
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'events'))
import connector as cx  # noqa: E402
import event_extract as evx  # noqa: E402
import run_events  # noqa: E402
import run_local  # noqa: E402
import shape as shapemod  # noqa: E402

gatemod, planmod, storemod = cx.gatemod, cx.planmod, cx.storemod
sys.path.insert(0, str(cx.ROOT / 'security' / 'pull_gate'))
import pull_notice as noticemod  # noqa: E402

TEMPLATES = HERE / 'demo'
ISSUER = 'Project owner (demo tenant)'
STAGE2 = 'assessment-pull'     # the name: of .github/workflows/assessment-pull.yml
PLAIN = re.compile(r'[a-z0-9][a-z0-9-]{0,40}')
SKIP = 'this run reads the worker extract only (ASM-023)'
SKIP_EVENTS = 'this run reads one event extract only (ASM-025)'
GRANT_NOTE = ('granted.csv was written from the pull plan by assessment/connector/demo_pull.py. On the demo tenant the '
              'grant is asserted, not exported from the tenant: it does not show what the demo API client can read. '
              'A customer exports their integration group\'s domains instead (security/pull_gate/RUNBOOK.md, step 3).\n')
KEY_NOTE = ('record_key.txt signs pull_record.json. It was made for this run only and travels with the pull so the record '
            'can be checked (WDPULL_RECORD_KEY=$(cat record_key.txt) python3 security/pull_gate/pull_record.py verify '
            'pull_record.json). A customer makes and keeps their own key and never hands it over (RUNBOOK.md, step 6).\n')


def settings(env=None):
    """Host, tenant and API client from the tenant-write secrets, as capture/bulk.py derives them, under the gate's
    variable names (pull_gate.ENV)."""
    env = dict(os.environ if env is None else env)
    if env.get('MIGRATE_SETTINGS'):
        env = {**json.loads(env['MIGRATE_SETTINGS']), **{k: v for k, v in env.items() if k != 'MIGRATE_SETTINGS'}}
    return {'WDPULL_SERVICES_HOST': env['WORKDAY_SERVICES_HOST'],
            'WDPULL_TENANT': env['WORKDAY_TENANT_URL'].rstrip('/').split('/')[-1],
            'WDPULL_CLIENT_ID': env.get('WORKDAY_MIGRATE_CLIENT_ID') or env['WORKDAY_CLIENT_ID'],
            'WDPULL_CLIENT_SECRET': env['WORKDAY_MIGRATE_CLIENT_SECRET'],
            'WDPULL_REFRESH_TOKEN': env['WORKDAY_REFRESH_TOKEN']}


BROKER_URL = 'https://workday-data-map.wdmap.workers.dev'
CONNECTION = re.compile(r'c_[a-f0-9]{12}')
BROKER_USER = 'Service-account connection through the read broker (read requests only)'


def broker_route(request):
    """(connection, pin) when the request reads through the broker, else None. Both or neither (CONN-004)."""
    if 'connection' not in request and 'pin' not in request:
        return None
    c, p = str(request.get('connection', '')), str(request.get('pin', ''))
    if not CONNECTION.fullmatch(c) or not gatemod.BROKER_PIN.fullmatch(p):
        raise ValueError('a broker request needs both connection (c_ and 12 hex) and pin (tp_ and 22 characters)')
    return c, p


def broker_settings(pin):
    """The gate's tenant for a broker pull: the stand-in host and the tenant pin. A per-run random stand-in token lets
    the connector's session add a header the broker transport drops: it is never sent anywhere, and the gate's
    secret scan would find it if it were ever written."""
    return {'WDPULL_SERVICES_HOST': gatemod.BROKER_HOST, 'WDPULL_TENANT': pin, 'WDPULL_ACCESS_TOKEN': secrets.token_urlsafe(32)}


def masks(wd):
    """::add-mask:: lines for the host and tenant name (and the host's labels), beside the settings mask step."""
    if wd['WDPULL_SERVICES_HOST'] == gatemod.BROKER_HOST:
        return []   # a broker run holds no host, tenant name or client id: the pin is public
    host, tenant = wd['WDPULL_SERVICES_HOST'], wd['WDPULL_TENANT']
    vals = {host, host.lower(), tenant, tenant.lower(), wd['WDPULL_CLIENT_ID']} | set(host.split('.')) | set(host.lower().split('.'))
    return [f'::add-mask::{v}' for v in sorted(vals, key=len, reverse=True)
            if len(v) >= 3 and v.lower() not in ('com', 'workday', 'myworkday', 'www')]


def scrub(text, wd):
    """A message safe for the public log: the host, tenant name and client id replaced, whatever their case."""
    if wd.get('WDPULL_SERVICES_HOST') == gatemod.BROKER_HOST:
        return text     # a broker run holds no host, tenant name or client id (the pin is public)
    for k, label in (('WDPULL_SERVICES_HOST', '<host>'), ('WDPULL_TENANT', '<tenant>'), ('WDPULL_CLIENT_ID', '<client>')):
        if wd.get(k):
            text = re.sub(re.escape(wd[k]), label, text, flags=re.I)
    return text


def load_template(name):
    if not PLAIN.fullmatch(str(name)):
        raise ValueError('the request names no template (lower-case letters, digits and -)')
    p = TEMPLATES / f'{name}.json'
    if not p.is_file():
        raise ValueError('the request names a template that is not on main')
    return json.loads(p.read_text())


def build_config(template, request_name, wd, today):
    """The run file for this run: the template, with the tenant from the credential, a run id from the request name
    and the deletion date. It holds no secret (the gate checks that)."""
    cfg = json.loads(json.dumps(template['run']))
    cfg['run_id'] = 'pull-' + Path(request_name).stem
    cfg['tenant'] = {'host': wd['WDPULL_SERVICES_HOST'].lower(), 'name': wd['WDPULL_TENANT']}
    if wd['WDPULL_SERVICES_HOST'] == gatemod.BROKER_HOST:
        cfg['runner']['integration_user'] = BROKER_USER
    cfg['store']['delete_by'] = (today + dt.timedelta(days=int(template.get('retention_days', 30)))).isoformat()
    return cfg


def demo_grant(plan, path):
    """Write granted.csv from the plan and read it back the way the gate reads a customer's export. See the module
    text: on the demo tenant this is an assertion."""
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['domain', 'permissions'])
        for d in plan['domains']:
            w.writerow([d['domain'], ';'.join(planmod.READ_PERMISSIONS)])
    return gatemod.read_granted(path)


def build_reads(cfg, plan, mapping, query=None, fields=None, skip=SKIP):
    """The read list: the one WQL read the mapping needs, every other source of the plan skipped with the reason.
    query and fields: the read of an event mapping (ASM-025); left out, the worker extract's."""
    reads = cx.default_reads(cfg, plan)
    src = mapping['read_source']
    covers = cx.source_covers(plan)
    kept = [r for r in reads['reads'] if r['source'] != src]
    for r in kept:
        r.setdefault('skip', skip)
    reads['reads'] = [{'source': src, 'covers': covers[src], 'query': query or shapemod.query(mapping),
                       'fields': fields or shapemod.fields(mapping)}] + kept
    return reads


def lookup_scope(mapping):
    """The notice's sentences for the lookups a mapping needs (ASM-029): each lookup's read, and how a prompt is
    answered from one. Empty for a mapping with none."""
    out, lks = [], evx.load_lookups()
    for name in evx.lookups_of(mapping):
        out += evx.lookup_scope(lks[name])
    for alias, name in (mapping.get('prompt_lookups') or {}).items():
        src = mapping['data_source'].split('(')[0]
        out.append(f"{src} is read once for each id the {lks[name]['data_source']} read gave, prompted with {alias} "
                   f"(not selected), at most {lks[name]['max_values']} reads; the ids stay in the sealed pull and the "
                   'private store until the deletion date, never in a table, this repository or the job log.')
    return out


def _one_pull(name, cfg, cred, granted, reads, transport, out, work, key, today, now):
    """One gated pull into its own folder: out/pulls/<name>/ keeps its read list, progress, signed record and log,
    and extract/ its rows. Returns (the folder, the signed record)."""
    dest, w = out / 'pulls' / name, work / name
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = work / f'{name}.log'
    try:
        record, _ = cx.pull(cfg, cred, granted, reads, transport, w, key, log, today=today, now=now)
        cx.write_extract(reads, w, dest / 'extract')
        for f in ('progress.json', 'pull_record.json'):
            shutil.copyfile(w / f, dest / f)
    finally:
        cx._private_write(dest / 'reads.json', json.dumps(reads, indent=1) + '\n')
        if log.exists():
            shutil.copyfile(log, dest / 'pull.log')
        for failed in w.glob('pull_record.failed-*.json') if w.is_dir() else []:
            shutil.copyfile(failed, dest / failed.name)
    return dest, record


def _rows(dest, reads):
    """The rows one pull wrote, from its one live read's extract file."""
    live = [r for r in reads['reads'] if not r.get('skip')][0]
    p = dest / 'extract' / cx.extract_name(live['source'])
    return evx.read_jsonl(p) if p.is_file() else []


def pull_with_lookups(cfg, plan, mapping, lookups, cred, granted, transport, out, work, key, today, now):
    """ASM-029: the lookups first, each its own gated pull (the fiscal periods to join, every company's id), then
    the mapping's source once per company id, each its own gated pull. The join rows go to extract/<lookup source>.jsonl
    and every company's rows to the one extract file of the source, for run_events.py. The ids stay in this process
    and the private folder.

    The lines this adds to the public job log are fixed: never how many ids were read, how many reads were made, or
    whether one company's read failed (that is written to the read's folder, failed.txt, and the results note that
    FIN-03 is on part of the companies). Only a failure of a lookup, which every run makes the same way, ends the run,
    as a failed single read always has. The table states run_events prints (shaped or not) are the same lines every
    event template prints. The signed record at the top of the folder is the last good read's, else the last
    lookup's. Each read's own read list, record and log stay in pulls/<read>/ of the sealed artifact."""
    pf, lks, values, capped = set(plan['fields']), evx.load_lookups(), {}, False
    (out / 'extract').mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in lookups:
        lk = lks[name]
        reads = build_reads(cfg, plan, mapping, evx.lookup_query(lk), evx.lookup_fields(lk), SKIP_EVENTS)
        dest, _ = _one_pull(f'lookup-{name}', cfg, cred, granted, reads, transport, out, work, key, today, now)
        rows = _rows(dest, reads)
        if lk['kind'] == 'join':
            cx._private_write(out / 'extract' / f"{lk['data_source']}.jsonl", ''.join(json.dumps(r) + '\n' for r in rows))
        else:
            ids, capped = evx.read_lookup(rows, lk)
            values[name] = ids
            (dest / 'extract').exists() and shutil.rmtree(dest / 'extract')    # the ids are used, not kept
            cx._private_write(dest / 'ids.json', json.dumps({'ids': len(ids), 'capped_at_max_values': capped}) + '\n')
        shutil.copyfile(dest / 'pull_record.json', out / 'pull_record.json')    # replaced by a later read's
    prompted = list((mapping.get('prompt_lookups') or {}).items())
    if len(prompted) > 1:
        raise ValueError('a mapping may answer one prompt from a lookup')
    # one read per id of the prompt lookup; with no prompt lookup, the one read with no run value
    each = [{prompted[0][0]: v} for v in values[prompted[0][1]]] if prompted else [{}]
    rows, partial = [], bool(prompted and capped)
    for n, given in enumerate(each, 1):
        reads = build_reads(cfg, plan, mapping, evx.query(mapping, pf, today, given), evx.fields(mapping, pf), SKIP_EVENTS)
        try:
            dest, _ = _one_pull(f'read-{n:03d}', cfg, cred, granted, reads, transport, out, work, key, today, now)
        except Exception as e:  # noqa: BLE001 - one company's read, whatever failed (a 401 or "expired" included: it
            # can depend on the company, and a dead refresh token already failed the lookups): private, never logged
            cx._private_write(out / 'pulls' / f'read-{n:03d}' / 'failed.txt', f'{type(e).__name__}: {e}\n')
            partial = True
            continue
        rows += _rows(dest, reads)
        shutil.copyfile(dest / 'pull_record.json', out / 'pull_record.json')    # the run date is the last read's
    src = mapping['data_source'].split('(')[0]
    cx._private_write(out / 'extract' / f'{src}.jsonl', ''.join(json.dumps(r) + '\n' for r in rows))
    if partial:     # private: the results say FIN-03 was measured on part of the companies
        cx._private_write(out / run_events.PARTIAL, json.dumps({'partial': True}) + '\n')
    return ['lookup reads done: ' + ', '.join(lks[n]['data_source'] for n in lookups),
            f'{src} reads done, one for each id of the lookup (how many, and each read\'s status, are in the sealed artifact)']


def outside_plan(mapping, plan):
    """Mapping fields that stand for nothing in the plan: the query would read what the staff notice does not list."""
    allowed = set(plan['fields'])
    return sorted(c for c, s in mapping['columns'].items()
                  if s.get('field') and c != 'id' and s.get('stands_for') not in allowed)


def demo_context(env):
    """The grant is asserted from the plan (demo_grant), which is only honest for the demo tenant. So this runs only as
    stage 2 of the pull workflow: a GitHub Actions workflow_run of the workflow named assessment-pull, which GitHub
    starts from main's copy with the demo tenant's credentials. Anywhere else (a laptop, another workflow, a customer's
    credentials in the environment) it refuses before anything is read or written. The unit tests pass these
    variables in their own env; there is no command-line switch."""
    return (env.get('GITHUB_ACTIONS') == 'true' and env.get('GITHUB_WORKFLOW') == STAGE2
            and env.get('GITHUB_EVENT_NAME') == 'workflow_run')


def run(request, request_name, out_dir, env=None, transport=None, today=None, now=None, work=None):
    """Returns (exit code, lines safe to print)."""
    env = dict(os.environ if env is None else env)
    if not demo_context(env):
        return 1, [f'REFUSED: demo_pull.py asserts the grant from the plan, so it runs only as stage 2 of the {STAGE2} '
                   'workflow on the demo tenant. A customer pull uses connector.py with their exported granted.csv']
    try:
        # Before the first byte: the folder must be outside the repository, any git work tree and any public/ folder.
        out = storemod.root(str(out_dir))
    except storemod.StoreError:
        return 1, ['REFUSED: the output folder must be a private folder outside the repository and any git work tree']
    said = []
    try:
        route = broker_route(request)
    except ValueError as e:
        return 1, [f'REFUSED: {e}']
    wd = broker_settings(route[1]) if route else settings(env)
    said += masks(wd)
    today = today or dt.date.today()
    work = Path(work) if work else out.parent / f'{out.name}-work'
    log_path = out.parent / f'{out.name}-pull.log'
    try:
        template = load_template(request.get('template'))
        events = template.get('kind') == 'events'       # ASM-025: one event table, shaped by assessment/events
        if events and not PLAIN.fullmatch(str(template['mapping']).removesuffix('.json').replace('_', '-')):
            raise ValueError('the template names no event mapping')
        mapping = evx.load_mapping(evx.MAPPINGS / template['mapping']) if events else \
            shapemod.load_mapping(TEMPLATES / template['mapping'])
        cfg = build_config(template, request_name, wd, today)
        plan = planmod.build_plan(cfg['packs'])
        if events:
            # only the fields that stand for a field of the plan are selected, so the query cannot read outside it
            bad = evx.outside_plan(mapping, set(plan['fields']))
            unnamed = [r for r in bad if not mapping['fields'][r].get('field')]
            if unnamed:     # the data source has no such field (a period end, say): nothing honest could be shaped
                raise gatemod.PullRefused(f"the data source has no field for: {', '.join(unnamed)}; nothing is read")
            if bad:
                raise gatemod.PullRefused(f"the plan for these packs names no field for: {', '.join(bad)}")
            # The plan names catalogue fields (for BP-02, an event record's and a performance review's); the read
            # takes every business process type, the row key, a filter field and the source's prompts. The notice
            # and the preview say so in full.
            cfg['read_scope'] = evx.scope(mapping, set(plan['fields']), today) + lookup_scope(mapping)
        else:
            bad = outside_plan(mapping, plan)
            if bad:
                raise gatemod.PullRefused(f"the mapping reads fields outside the plan for these packs: {', '.join(bad)}")
        cfg = noticemod.issue(cfg, plan, today.isoformat(), ISSUER)
        granted = demo_grant(plan, out / 'granted.csv')
        lookups = evx.lookups_of(mapping) if events else []
        if lookups:     # ASM-029: the lookups are read first; the read list shown is the first of them
            lk = evx.load_lookups()[lookups[0]]
            reads = build_reads(cfg, plan, mapping, evx.lookup_query(lk), evx.lookup_fields(lk), SKIP_EVENTS)
        else:
            reads = build_reads(cfg, plan, mapping, evx.query(mapping, set(plan['fields']), today),
                                evx.fields(mapping, set(plan['fields'])), SKIP_EVENTS) if events else \
                build_reads(cfg, plan, mapping)
        key = secrets.token_hex(32)
        # Kept before the pull starts, so the signed record of a failed pull can be verified too.
        cx._private_write(out / 'record_key.txt', key + '\n')
        cx._private_write(out / 'record_key.README.txt', KEY_NOTE)
        cx._private_write(out / 'run.json', json.dumps(cfg, indent=1) + '\n')
        cx._private_write(out / 'reads.json', json.dumps(reads, indent=1) + '\n')
        cx._private_write(out / 'notice.md', noticemod.render(cfg, plan))
        cx._private_write(out / 'what-we-read.md', cx.preview(cfg, reads))
        cx._private_write(out / 'granted.README.txt', GRANT_NOTE)
        said.append('gate inputs written: run.json, granted.csv, notice.md, reads.json, what-we-read.md')
        cred = gatemod.Credential.from_env(wd)
        if route:
            cred.source = 'broker'
            if transport is None:
                sys.path.insert(0, str(cx.ROOT))
                from tenant_access.broker import Broker
                transport = cx.BrokerTransport(Broker(env.get('BROKER_URL') or BROKER_URL, route[0], route[1], env=env), route[1])
        transport = transport or cx.HttpTransport(timeout=300)
        if lookups:
            said += pull_with_lookups(cfg, plan, mapping, lookups, cred, granted, transport, out, work, key, today, now)
        else:
            record, progress = cx.pull(cfg, cred, granted, reads, transport, work, key, log_path, today=today, now=now)
            cx.write_extract(reads, work, out / 'extract')
            for name in ('progress.json', 'pull_record.json'):
                shutil.copyfile(work / name, out / name)
            said.append(f"pull {record['status']}: " + ', '.join(f"{s} {st['status']}" for s, st in progress['reads'].items()
                                                                  if st['status'] != 'skipped'))
        if events:
            written, status = run_events.run([out], today=today)
            said += [f'wrote {w}' for w in written] + [f'{t}: {st}' for t, st in status['tables'].items()]
            said.append(f"events pack: {status['events']}")
            code = 0 if status['events'] == 'ok' else 1
        else:
            written, status = run_local.run(out, TEMPLATES / template['mapping'], today=today)
            said += [f'wrote {w}' for w in written] + [f"people pack: {status['people']}", f"controls pack: {status['controls']}"]
            code = 0 if status['people'] == 'ok' else 1
    except gatemod.PullRefused as e:
        cx._private_write(out / 'refused.txt', '\n'.join(e.reasons) + '\n')
        said += [f'REFUSED: {scrub(r, wd)}' for r in e.reasons]
        code = 1
    except Exception as e:  # noqa: BLE001 - the text may hold a tenant value: it goes to the private folder
        cx._private_write(out / 'failed.txt', f'{type(e).__name__}: {e}\n')
        text = ' (the message is in failed.txt, in the sealed artifact)'
        if isinstance(e, (cx.TokenExpired, cx.CannotRead, storemod.StoreError, run_local.Refused)):
            text = ': ' + scrub(str(e), wd)
        elif isinstance(e, RuntimeError) and re.match(r'(GET|POST) /', str(e)):
            text = ': ' + scrub(str(e).split(' (')[0], wd)     # the request and its HTTP status, without the tenant's own text
        said.append(f'FAILED: {type(e).__name__}{text}')
        code = 3 if isinstance(e, cx.TokenExpired) else 1
    finally:
        if log_path.exists():
            shutil.copyfile(log_path, out / 'pull.log')
        for failed in work.glob('pull_record.failed-*.json') if work.is_dir() else []:
            shutil.copyfile(failed, out / failed.name)
        shutil.rmtree(work, ignore_errors=True)
        log_path.unlink(missing_ok=True)
    return code, said


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        code, said = run(json.loads(Path(argv[0]).read_text()), Path(argv[0]).name, argv[1])
    except Exception as e:  # noqa: BLE001 - never a traceback in the public log: it could quote a setting
        print(f'FAILED before the pull: {type(e).__name__}')
        return 1
    for line in said:
        print(line, flush=True)
    return code


if __name__ == '__main__':
    sys.exit(main())
