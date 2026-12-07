"""INT-026 slice 2: load the carried items of a cutover run (cutover/inflight.py) into the blueprint's approvals inbox.

    python3 -m cutover.load --run <cutover run dir> [--staging-run <draft_document staging run>] [--apply --run-by NAME] [psql args...]

Reads <run>/landing.json and writes it through core_load_inflight() (core migration 0062), inside one load batch and
one transaction. Without --apply the same calls run and are rolled back, so the dry run shows exactly what would load.

  job changes   carried as change_job, stored as hr_event stores it ({request, route}) after the blueprint's own checks
                (hr_event_plan), when the requester could have raised it and the Workday approver is the manager the
                blueprint routes it to; the manager_approval task goes to that manager, and any other step the route
                needs (an HR partner's grade review for pay outside the grade) is posted as hr_event posts it. Re-raised,
                with the reason, when the checks block it, when nobody is named as requester, when the person or the
                approver has left, or when the employment, the approver, the requester or any position, job profile,
                team or location it names was not loaded
  delegations   never loaded: cutover/inflight.py re-raises every one, and core_load_inflight refuses any it is sent,
                because only the delegator may hand someone their approvals. Each delegator re-creates theirs in the
                approvals inbox. Blueprint role assignments must be loaded before this runs: without them no requester
                holds a role that could raise a change, and every job change is re-raised
  finance items (INT-043) carried from the draft staging holds for each one (node migrate/cli.mjs stage --entity
                draft_document): finance fin_load_inflight writes it as a draft under the loaded rows' Workday ids and
                submits it through the blueprint's own routing (FIN-021) for the Workday requester, who must hold a
                finance role for the company. Re-raised, with the reason, when no draft was staged for it, when a row it
                names was not loaded, when the blueprint's checks refuse it, or when the blueprint routes it to other
                approvers than the ones Workday is waiting on. Without --staging-run every finance item is re-raised

A run from tenant data is applied (or dry-run against a database) only by a login granted core_loader and
core_cutover_loader and nothing above them: not a superuser, BYPASSRLS, the owner or core_app. Synthetic runs may
also run as the owner. A tenant run is read only from the private store.

Writes <run>/load_report.json (outcome per item, Workday ids only, in the private store) and prints counts only.
"""
from __future__ import annotations

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging.location import LocationError, require_private, synthetic  # noqa: E402


def staged_drafts(run_dir):
    """{document Workday id: document} from a draft_document staging run, read through the staging contract check
    (migrate/stage/export.py), in the shape finance fin_load_inflight takes (as READERS.draft_document in stage.js)."""
    out_file = Path(tempfile.mkdtemp(prefix='cutover-drafts-')) / 'rows.json'
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'migrate' / 'stage' / 'export.py'), str(run_dir), str(out_file),
                            'core.company', 'finance.document', 'finance.document_line'], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f'cutover: the staging run was refused ({(r.stderr or r.stdout).strip()[:200]})')
        run = json.loads(out_file.read_text())['tables']
    finally:
        shutil.rmtree(out_file.parent, ignore_errors=True)
    companies = {c['id']: c['code'] for c in run['core.company']}
    lines = {}
    for line in run['finance.document_line']:
        lines.setdefault(line['document_id'], []).append(line)
    docs = {}
    for d in run['finance.document']:
        if d['state'] != 'draft':
            continue
        x = d['external_ids'] if isinstance(d['external_ids'], dict) else json.loads(d['external_ids'] or '{}')
        keyed = {k['line_no']: k for k in x.get('lines', [])}
        own = sorted(lines.get(d['id'], []), key=lambda k: k['line_no'])
        if companies.get(d['company_id']) != x.get('company') or len(own) != len(keyed) or any(k['line_no'] not in keyed for k in own):
            sys.exit('cutover: a staged draft does not match its lines or company')
        docs[x['workday']] = {
            'doc_type': d['doc_type'], 'company_workday_id': x['company'], 'party_workday_id': x.get('party'),
            'number': d.get('number'), 'doc_date': str(d['doc_date'])[:10],
            'due_date': str(d['due_date'])[:10] if d.get('due_date') else None, 'currency': d['currency'],
            'lines': [{'line_no': k['line_no'], 'amount': str(k['amount']), 'description': k.get('description'),
                       'account_code': keyed[k['line_no']].get('account_code'),
                       'dimensions': keyed[k['line_no']].get('dimensions') or []} for k in own]}
    return docs


def finance_plan(landing, finance, drafts):
    """(fin_load_inflight items, results for items that cannot be sent). Workday's requester and the approver it
    waits on come from the cutover extract; the document from staging."""
    tasks = {}
    for t in landing.get('bp_task', []):
        tasks.setdefault(t['bp_instance_id'], []).append(t)
    items, left = [], []
    for i in landing.get('bp_instance', []):
        if i['workday_id'] not in finance:
            continue
        doc = drafts.get((i.get('input') or {}).get('document_workday_id'))
        if doc is None:
            left.append({'workday_id': i['workday_id'], 'outcome': 're_raise',
                         'reason': 'no draft of the document was staged (stage --entity draft_document)'})
            continue
        items.append({'workday_id': i['workday_id'], 'initiator_workday_id': i.get('initiator_workday_id'),
                      'approver_workday_ids': sorted({t['assignee_workday_id'] for t in tasks.get(i['id'], []) if t.get('assignee_workday_id')}),
                      'document': doc})
    return items, left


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


def script(core_plan, apply, finance_items=()):
    """One transaction: open a batch, load, close it, then commit (apply) or roll back (dry run). The plan goes on
    stdin in a dollar quote whose tag is checked not to occur in it (one argument is capped at 128 KiB)."""
    body = json.dumps(core_plan)
    fin = json.dumps({'items': list(finance_items)})
    tag = '$plan_' + secrets.token_hex(8) + '$'
    if tag in body or tag in fin:
        sys.exit('cutover: could not quote the plan')
    fin_call = f"select fin_load_inflight({tag}{fin}{tag}::jsonb);\n" if finance_items else ''
    return f"""begin;
select core_open_load_batch(:'run_by', :'source') \\gset
select core_load_inflight({tag}{body}{tag}::jsonb);
{fin_call}select core_close_load_batch() \\gset
{'commit' if apply else 'rollback'};
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--run-by', help='the person running the load, by name or work email (on the load batch)')
    ap.add_argument('--staging-run', type=Path, help='a draft_document staging run: carries the finance items (INT-043)')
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
    landing = json.loads((args.run / 'landing.json').read_text())
    core_plan, finance = plan(landing)
    drafts = staged_drafts(args.staging_run) if args.staging_run and finance else {}
    fin_items, fin_left = finance_plan(landing, set(finance), drafts)
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-v', f'run_by={args.run_by.strip()}',
                        '-v', f"source=cutover:{args.run.name}", *pg], input=script(core_plan, args.apply, fin_items),
                       capture_output=True, text=True)
    if r.returncode:
        err = [line for line in r.stderr.splitlines() if line.startswith(('ERROR:', 'FATAL:', 'psql:'))]
        sys.exit(f'cutover: the database refused the load ({(err[0] if err else "no message")[:200]})')
    answers = [json.loads(line)['results'] for line in r.stdout.splitlines() if line.startswith('{')]
    results = [x for a in answers for x in a] + fin_left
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
