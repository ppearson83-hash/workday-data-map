"""INT-026 slice 2: load the carried items of a cutover run (cutover/inflight.py) into the blueprint's approvals inbox.

    python3 -m cutover.load --run <cutover run dir> [--apply --run-by NAME] [psql args...]

Reads <run>/landing.json and writes it through core_load_inflight() (core migration 0062), inside one load batch and
one transaction. Without --apply the same calls run and are rolled back, so the dry run shows exactly what would load.

  job changes   carried as change_job, stored as hr_event stores it ({request, route}) after the blueprint's own checks
                (hr_event_plan): the manager_approval task goes to the Workday approver, and any other step the route
                needs (an HR partner's grade review for pay outside the grade) is posted as hr_event posts it. Re-raised,
                with the reason, when the checks block it, when nobody is named as requester, when the person or the
                approver has left, or when the employment, the approver, the requester or any position, job profile,
                team or location it names was not loaded
  delegations   never loaded: cutover/inflight.py re-raises every one, and core_load_inflight refuses any it is sent,
                because only the delegator may hand someone their approvals. Each delegator re-creates theirs in the
                approvals inbox. Blueprint role assignments must be loaded before this runs: without them no requester
                holds a role that could raise a change, and every job change is re-raised
  finance items re_raise for now: staging does not yet carry draft finance documents, and only the Finance module's
                routing (FIN-021) may start their approval, by line dimensions

A run from tenant data is applied (or dry-run against a database) only by a login granted core_loader and
core_cutover_loader and nothing above them: not a superuser, BYPASSRLS, the owner or core_app. Synthetic runs may
also run as the owner. A tenant run is read only from the private store.

Writes <run>/load_report.json (outcome per item, Workday ids only, in the private store) and prints counts only.
"""
from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging.location import LocationError, require_private, synthetic  # noqa: E402


def plan(landing):
    """(core plan, finance item ids) from landing.json."""
    tasks = {t['bp_instance_id']: t for t in landing.get('bp_task', [])}
    instances, finance = [], []
    for i in landing.get('bp_instance', []):
        if i['bp_type'] == 'change_job':
            t = tasks[i['id']]
            instances.append({'id': i['id'], 'bp_type': 'change_job', 'bp_version': 1, 'workday_id': i['workday_id'],
                              'subject_workday_id': i['subject_workday_id'], 'initiator_workday_id': i.get('initiator_workday_id'),
                              'effective_date': i['effective_date'], 'request': (i.get('input') or {}).get('request') or {},
                              'task': {'id': t['id'], 'assignee_workday_id': t['assignee_workday_id']}})
        else:
            finance.append(i['workday_id'])
    delegations = [{k: d[k] for k in ('id_key', 'delegator_workday_id', 'delegate_workday_id', 'valid_during', 'bp_types')}
                   for d in landing.get('task_delegation', [])]
    return {'instances': instances, 'delegations': delegations}, finance


def login_kind(pg):
    """cutover_loader for a login granted core_cutover_loader and core_loader and nothing above them; else other."""
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *pg, '-c', """select case when r.rolsuper or r.rolbypassrls
                                      or pg_has_role(session_user, (select relowner from pg_class where oid = 'event_log'::regclass), 'usage')
                                      or pg_has_role(session_user, 'core_app', 'member') then 'other'
                                    when pg_has_role(session_user, 'core_cutover_loader', 'member')
                                     and pg_has_role(session_user, 'core_loader', 'member') then 'cutover_loader'
                                    else 'other' end
                       from pg_roles r where r.rolname = session_user"""], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else 'other'


def script(core_plan, apply):
    """One transaction: open a batch, load, close it, then commit (apply) or roll back (dry run). The plan goes on
    stdin in a dollar quote whose tag is checked not to occur in it (one argument is capped at 128 KiB)."""
    body = json.dumps(core_plan)
    tag = '$plan_' + secrets.token_hex(8) + '$'
    if tag in body:
        sys.exit('cutover: could not quote the plan')
    return f"""begin;
select core_open_load_batch(:'run_by', :'source') \\gset
select core_load_inflight({tag}{body}{tag}::jsonb);
select core_close_load_batch() \\gset
{'commit' if apply else 'rollback'};
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--run-by', help='the person running the load, by name or work email (on the load batch)')
    args, pg = ap.parse_known_args(argv)
    if not (args.run_by or '').strip():
        sys.exit('cutover: give --run-by, the person running the load (it goes on the load batch, dry run too)')
    report = json.loads((args.run / 'report.json').read_text())
    tenant = not synthetic([report.get('source')])
    try:
        require_private(args.run, [report.get('source')])
    except LocationError as e:
        sys.exit(f'cutover: {e}')
    if report.get('target') != 'blueprint':
        sys.exit('cutover: only a run made for the blueprint target has rows to load')
    if tenant and login_kind(pg) != 'cutover_loader':
        sys.exit('cutover: a run from tenant data is loaded only by the least-privilege cutover loader login '
                 '(granted core_loader and core_cutover_loader, nothing above them: INT-026)')
    core_plan, finance = plan(json.loads((args.run / 'landing.json').read_text()))
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-v', f'run_by={args.run_by.strip()}',
                        '-v', f"source=cutover:{args.run.name}", *pg], input=script(core_plan, args.apply),
                       capture_output=True, text=True)
    if r.returncode:
        err = [line for line in r.stderr.splitlines() if line.startswith(('ERROR:', 'FATAL:', 'psql:'))]
        sys.exit(f'cutover: the database refused the load ({(err[0] if err else "no message")[:200]})')
    results = json.loads([line for line in r.stdout.splitlines() if line.startswith('{')][-1])['results']
    results += [{'workday_id': w, 'outcome': 're_raise',
                 'reason': 'staging does not yet carry draft finance documents; the Finance module routes them afresh'}
                for w in finance]
    counts = {}
    for x in results:
        counts[x['outcome']] = counts.get(x['outcome'], 0) + 1
    sent = len(core_plan['instances']) + len(core_plan['delegations']) + len(finance)
    out = {'mode': 'apply' if args.apply else 'dry_run', 'carried_items': sent, 'results_count': len(results),
           'balanced': sent == len(results), 'by_outcome': counts, 'results': results}
    (args.run / 'load_report.json').write_text(json.dumps(out, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: out[k] for k in ('mode', 'carried_items', 'results_count', 'balanced', 'by_outcome')}, sort_keys=True))
    return 0 if out['balanced'] else 1


if __name__ == '__main__':
    sys.exit(main())
