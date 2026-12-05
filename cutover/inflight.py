"""INT-026: at cutover, list each manager's in-flight approvals and delegations and say what happened to each.

The migration moves master data and balances (HR-008, the Business Central pipeline). This covers what was still open
in Workday on cutover day, so a team's requests do not vanish between two systems. Each open item lands on exactly one
manager's list with one outcome:

  carried      it continues in the new system: for the blueprint, as a bp_instance with its open approval bp_task
               (or a task_delegation for a delegation), written to landing.json for the loader
  re_raise     the requester must raise it again in the new system, with the reason (Business Central has no API that
               starts an approval workflow)
  closed       nothing to do: decided in Workday before cutover (never re-raised), or a delegation that has ended

    python3 -m cutover.inflight <open_items.json> --cutover YYYY-MM-DD --target blueprint|business_central --run-id <id>

writes to <WDMAP_SNAPSHOT_DIR>/cutover/<id>, the private store (ASM-005). --out <dir> picks another folder, which for
tenant data is held to the same rule: never inside this repository, a git work tree or a public/ folder.

Input (the open-items extract; the Workday side is one source in migrate/src/workday.js, INT-023):
    {"source": "workday:open_items" | "synthetic:...", "items": [
      {"workday_id": "...", "kind": "requisition|expense_report|supplier_invoice|job_change|delegation",
       "status": "in_progress|approved|completed|denied|cancelled|rescinded", "decided_on": "YYYY-MM-DD" or null,
       "awaiting": "<manager's Workday worker id>",                       (approvals)
       "delegator": "<id>", "delegate": "<id>", "from": "YYYY-MM-DD", "to": "YYYY-MM-DD",   (delegations)
       "subject": "<document or employment Workday id>", "requester": "<person who raised it>",
       "request": {...the proposed job change, as core 0026 takes it...}, "initiated_on": "YYYY-MM-DD"}]}

Output in <out>, which for tenant data must be the private store (staging/location.py, ASM-005):
    report.json       extracted count, listed count (they must be equal), outcomes by kind
    lists/<id>.json   one file per manager: only items awaiting them, or delegated by them
    landing.json      the bp_instance, bp_task and task_delegation rows carried items become (blueprint target)

A manager reads only their own list (manager_list). Item fields are copied by name only: no free text from Workday
reaches a list. Nothing here talks to Workday or writes to a database.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from staging.location import RUN_ID, LocationError, require_private, store  # noqa: E402

# Workday kind -> the blueprint process that carries it: (bp_type, version, approval step, assignee role, owning role,
# subject type). The steps and roles are the ones the blueprint processes define (core 0026, finance FIN-021).
PROCESS = {
    'requisition': ('fin_document_approval', 1, 'line_approval', 'dimension_holder', 'finance_partner', 'document'),
    'expense_report': ('fin_document_approval', 1, 'line_approval', 'dimension_holder', 'finance_partner', 'document'),
    'supplier_invoice': ('fin_document_approval', 1, 'line_approval', 'dimension_holder', 'finance_partner', 'document'),
    'job_change': ('change_job', 1, 'manager_approval', 'manager', 'manager', 'employment'),
}
KINDS = set(PROCESS) | {'delegation'}
OPEN = {'in_progress'}
DECIDED = {'approved', 'completed', 'denied', 'cancelled', 'rescinded'}
TARGETS = ('blueprint', 'business_central')
UNASSIGNED = 'unassigned'   # an open item naming no manager goes to HR operations, never dropped


class Refused(ValueError):
    pass


def _day(v):
    if v in (None, ''):
        return None
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError:
        raise Refused('a date in the extract is not YYYY-MM-DD') from None


def _id(kind, key):
    return str(uuid.UUID(hashlib.sha1(json.dumps(['int026', kind, key]).encode()).hexdigest()[:32], version=5))


def _who(item, field, i):
    """A person's Workday id, trimmed; None when absent. Anything but text is refused, never filed by guesswork."""
    v = item.get(field)
    if v is None:
        return None
    if not isinstance(v, str):
        raise Refused(f'item {i}: {field} is not a Workday id')
    return v.strip() or None


def owner(item):
    """The one manager whose list the item goes on: the delegator of a delegation, else the manager it awaits."""
    return (item['delegator'] if item['kind'] == 'delegation' else item['awaiting']) or UNASSIGNED


# MIGRATION RULE MIG-16 (migrate/PLAYBOOK.md)
def outcome(item, cutover, target):
    """(outcome, reason) for one checked open item."""
    kind, status = item['kind'], item['status']
    if kind == 'delegation':
        ends = _day(item.get('to'))
        if status in DECIDED - {'approved', 'completed'} or (ends is not None and ends < cutover):
            return 'closed', 'the delegation ended before cutover'
        if not item['delegator'] or not item['delegate'] or item['delegator'] == item['delegate']:
            return 're_raise', 'the delegation does not name two different people'
        if ends is None:
            return 're_raise', 'the delegation has no end date; the approvals inbox takes dated delegations only'
        if (_day(item.get('from')) or cutover) > ends:
            return 're_raise', 'the delegation starts after it ends'
        if target == 'business_central':
            return 're_raise', 'Business Central approval substitutes are set up by a person'
        if item.get('scope'):
            return 're_raise', 'the delegation covers only some processes in Workday; re-create it in the inbox for those processes'
        if (ends - max(_day(item.get('from')) or cutover, cutover)).days >= 366:
            return 're_raise', 'the delegation runs longer than a year, the most the approvals inbox allows'
        # Never carried: only the delegator may hand someone their approvals (core 0062, Platform review R3-2).
        return 're_raise', 'the delegator re-creates it in the approvals inbox; delegations are not carried'
    decided = _day(item.get('decided_on'))
    if status in DECIDED or (decided is not None and decided < cutover):
        return 'closed', 'decided in Workday before cutover'
    if target == 'business_central':
        return 're_raise', 'Business Central has no API that starts an approval workflow'
    if kind != 'job_change' and not item['requester']:
        return 're_raise', 'the extract does not name who raised it, so the inbox could not stop them approving their own'
    if kind == 'job_change' and not isinstance(item.get('request'), dict):
        return 're_raise', 'the extract does not carry the proposed change, so approving it could apply nothing'
    return 'carried', f'continues as {PROCESS[kind][0]} awaiting the same manager'


def plan(doc, cutover, target):
    if target not in TARGETS:
        raise Refused(f'target must be one of {", ".join(TARGETS)}')
    items = doc.get('items') if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise Refused('the extract has no items list')
    lists, landing, seen = {}, {'bp_instance': [], 'bp_task': [], 'task_delegation': [], 'fin_document_approval': []}, set()
    by = {}
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict) or it.get('kind') not in KINDS or not isinstance(it.get('workday_id'), str) or not it['workday_id'].strip():
            raise Refused(f'item {i}: needs a workday_id and a kind of {", ".join(sorted(KINDS))}')
        wid = it['workday_id'].strip()
        if wid in seen:
            raise Refused(f'item {i}: the same Workday id twice')
        seen.add(wid)
        if it.get('status') not in OPEN | DECIDED:
            raise Refused(f'item {i}: status must be one of {", ".join(sorted(OPEN | DECIDED))}')
        it = {**it, **{f: _who(it, f, i) for f in ('awaiting', 'delegator', 'delegate', 'requester', 'subject')}}
        what, why = outcome(it, cutover, target)
        who = owner(it)
        line = {'workday_id': wid, 'kind': it['kind'], 'outcome': what, 'reason': why,
                'workday_status': it.get('status'), 'initiated_on': it.get('initiated_on'), 'subject': it['subject']}
        if it['kind'] == 'delegation':
            start, ends = _day(it.get('from')) or cutover, _day(it.get('to'))
            line.update({'delegator': it['delegator'], 'delegate': it['delegate'], 'from': it.get('from'), 'to': it.get('to'),
                         'in_force_at_cutover': what != 'closed' and ends is not None and start <= cutover <= ends})
        else:
            line['awaiting'] = it['awaiting']
        lists.setdefault(who, []).append(line)
        by.setdefault(it['kind'], {}).setdefault(what, 0)
        by[it['kind']][what] += 1
        if what == 'carried':
            if it['kind'] == 'delegation':
                # Workday's end date is the last day of the delegation; the inbox range is [from, to + 1 day).
                start = max(_day(it.get('from')) or cutover, cutover)
                landing['task_delegation'].append({'id_key': wid, 'delegator_workday_id': it['delegator'], 'delegate_workday_id': it['delegate'],
                                                   'valid_during': f"[{start.isoformat()},{(_day(it['to']) + dt.timedelta(days=1)).isoformat()})",
                                                   'bp_types': None})
            else:
                bp_type, version, step, role, owning, subject_type = PROCESS[it['kind']]
                inst = _id('bp_instance', wid)
                if bp_type == 'change_job':
                    # As core 0026 starts it: the employment is the subject, the proposed change is input.request.
                    subj_type, subj, inp = 'employment', it['subject'], {'request': it['request']}
                else:
                    # As finance starts it (FIN-021): the requester is the subject, so the inbox stops them approving
                    # their own document; input.document_id is filled by the loader from document_workday_id.
                    subj_type, subj, inp = 'person', it['requester'], {'document_workday_id': it['subject']}
                landing['bp_instance'].append({'id': inst, 'bp_type': bp_type, 'bp_version': version, 'status': 'in_progress',
                                               'subject_type': subj_type, 'subject_workday_id': subj, 'initiator_workday_id': it['requester'],
                                               'workday_id': wid, 'workday_kind': it['kind'], 'input': inp, 'effective_date': cutover.isoformat()})
                landing['bp_task'].append({'id': _id('bp_task', wid), 'bp_instance_id': inst, 'step_key': step, 'step_type': 'approval',
                                           'assignee_role': role, 'owning_role': owning, 'waiting_on': 'approver',
                                           'status': 'open', 'assignee_workday_id': it['awaiting']})
                if bp_type == 'fin_document_approval':
                    # Only this row lets the process move its document (finance FIN-021). The document must be loaded
                    # first; the loader re-raises the item when it is not.
                    landing['fin_document_approval'].append({'bp_instance_id': inst, 'document_workday_id': it['subject']})
    listed = sum(len(v) for v in lists.values())
    report = {'cutover': cutover.isoformat(), 'target': target, 'source': doc.get('source'), 'extracted': len(items),
              'listed': listed, 'balanced': listed == len(items), 'managers': len([k for k in lists if k != UNASSIGNED]),
              'unassigned': len(lists.get(UNASSIGNED, [])), 'by_kind': by,
              'by_outcome': {o: sum(v.get(o, 0) for v in by.values()) for o in ('carried', 're_raise', 'closed')}}
    return report, lists, landing


def manager_list(lists, viewer):
    """What one manager sees: items awaiting them, delegations they gave or received, and the open approvals of a
    manager who delegated to them (a delegation still in force at cutover). Nothing else, from any list."""
    if viewer == UNASSIGNED:                                  # HR operations' list: items naming no manager
        return list(lists.get(UNASSIGNED, []))
    own = [x for x in lists.get(viewer, []) if viewer in (x.get('awaiting'), x.get('delegator'))]
    given_to_me = [x for who, items in lists.items() if who != viewer for x in items
                   if x['kind'] == 'delegation' and x.get('delegate') == viewer]
    covering = {x['delegator'] for x in given_to_me if x.get('in_force_at_cutover')}
    for_them = [x for who in sorted(covering) for x in lists.get(who, [])
                if x['kind'] != 'delegation' and x.get('awaiting') == who and x['outcome'] != 'closed']
    return own + given_to_me + for_them


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('extract', type=Path)
    ap.add_argument('--cutover', required=True)
    ap.add_argument('--target', required=True, choices=TARGETS)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument('--run-id', help='write to <WDMAP_SNAPSHOT_DIR>/cutover/<run id>')
    where.add_argument('--out', type=Path)
    a = ap.parse_args(argv)
    doc = json.loads(a.extract.read_text())
    try:
        if a.run_id is not None:
            if not RUN_ID.fullmatch(a.run_id):
                raise Refused('bad run id')
            try:
                parent = store.root() / 'cutover'
                parent.mkdir(exist_ok=True)
                parent.chmod(0o700)
                a.out = parent / a.run_id
            except store.StoreError as e:
                raise LocationError(str(e)) from None
        a.out = require_private(a.out, [doc.get('source') if isinstance(doc, dict) else None])
        report, lists, landing = plan(doc, _day(a.cutover) or dt.date.today(), a.target)
    except (LocationError, Refused) as e:
        print(f'cutover: {e}', file=sys.stderr)
        return 2
    (a.out / 'lists').mkdir(parents=True, exist_ok=True)
    for old in (a.out / 'lists').glob('*.json'):            # a rerun replaces the lists, never adds to them
        old.unlink()
    a.out.chmod(0o700)
    for who, items in lists.items():
        name = hashlib.sha256(who.encode()).hexdigest()[:16] if who != UNASSIGNED else UNASSIGNED
        (a.out / 'lists' / f'{name}.json').write_text(json.dumps({'manager_workday_id': who, 'items': items}, indent=1) + '\n')
    # The listed count is what the files hold, read back, not the count the plan made.
    report['listed'] = sum(len(json.loads(f.read_text())['items']) for f in (a.out / 'lists').glob('*.json'))
    report['balanced'] = report['listed'] == report['extracted']
    (a.out / 'landing.json').write_text(json.dumps(landing, indent=1, sort_keys=True) + '\n')
    (a.out / 'report.json').write_text(json.dumps(report, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: report[k] for k in ('extracted', 'listed', 'balanced', 'by_outcome')}, sort_keys=True))
    return 0 if report['balanced'] else 1


if __name__ == '__main__':
    sys.exit(main())
