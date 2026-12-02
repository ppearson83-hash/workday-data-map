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


def masks(wd):
    """::add-mask:: lines for the host and tenant name (and the host's labels), beside the settings mask step."""
    host, tenant = wd['WDPULL_SERVICES_HOST'], wd['WDPULL_TENANT']
    vals = {host, host.lower(), tenant, tenant.lower(), wd['WDPULL_CLIENT_ID']} | set(host.split('.')) | set(host.lower().split('.'))
    return [f'::add-mask::{v}' for v in sorted(vals, key=len, reverse=True)
            if len(v) >= 3 and v.lower() not in ('com', 'workday', 'myworkday', 'www')]


def scrub(text, wd):
    """A message safe for the public log: the host, tenant name and client id replaced, whatever their case."""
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
    wd = settings(env)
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
            cfg['read_scope'] = evx.scope(mapping, set(plan['fields']), today)
        else:
            bad = outside_plan(mapping, plan)
            if bad:
                raise gatemod.PullRefused(f"the mapping reads fields outside the plan for these packs: {', '.join(bad)}")
        cfg = noticemod.issue(cfg, plan, today.isoformat(), ISSUER)
        granted = demo_grant(plan, out / 'granted.csv')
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
        record, progress = cx.pull(cfg, cred, granted, reads, transport or cx.HttpTransport(timeout=300), work,
                                   key, log_path, today=today, now=now)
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
