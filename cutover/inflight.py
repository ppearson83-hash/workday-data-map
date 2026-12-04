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
       "subject": "<document or worker Workday id>", "initiated_on": "YYYY-MM-DD"}]}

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

# Workday kind -> the blueprint process that carries it (bp_type, version, approval step), or None.
PROCESS = {
    'requisition': ('fin_document_approval', 1, 'line_approval'),
    'expense_report': ('fin_document_approval', 1, 'line_approval'),
    'supplier_invoice': ('fin_document_approval', 1, 'line_approval'),
    'job_change': ('change_job', 1, 'manager_approval'),
}
KINDS = set(PROCESS) | {'delegation'}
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


def owner(item):
    """The one manager whose list the item goes on."""
    who = item.get('delegator') if item.get('kind') == 'delegation' else item.get('awaiting')
    return str(who).strip() if isinstance(who, str) and who.strip() else UNASSIGNED


def outcome(item, cutover, target):
    """(outcome, reason) for one open item."""
    kind, status = item['kind'], item.get('status')
    decided = _day(item.get('decided_on'))
    if kind == 'delegation':
        ends = _day(item.get('to'))
        if status in DECIDED - {'approved', 'completed'} or (ends is not None and ends < cutover):
            return 'closed', 'the delegation ended before cutover'
        if target == 'business_central':
            return 're_raise', 'Business Central approval substitutes are set up by a person'
        return 'carried', 'continues as a dated delegation in the approvals inbox'
    if status in DECIDED or (decided is not None and decided < cutover):
        return 'closed', 'decided in Workday before cutover'
    if target == 'business_central':
        return 're_raise', 'Business Central has no API that starts an approval workflow'
    return 'carried', f'continues as {PROCESS[kind][0]} awaiting the same manager'


def plan(doc, cutover, target):
    if target not in TARGETS:
        raise Refused(f'target must be one of {", ".join(TARGETS)}')
    items = doc.get('items') if isinstance(doc, dict) else None
    if not isinstance(items, list):
        raise Refused('the extract has no items list')
    lists, landing, seen = {}, {'bp_instance': [], 'bp_task': [], 'task_delegation': []}, set()
    by = {}
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict) or it.get('kind') not in KINDS or not isinstance(it.get('workday_id'), str) or not it['workday_id'].strip():
            raise Refused(f'item {i}: needs a workday_id and a kind of {", ".join(sorted(KINDS))}')
        wid = it['workday_id'].strip()
        if wid in seen:
            raise Refused(f'item {i}: the same Workday id twice')
        seen.add(wid)
        what, why = outcome(it, cutover, target)
        who = owner(it)
        line = {'workday_id': wid, 'kind': it['kind'], 'outcome': what, 'reason': why,
                'workday_status': it.get('status'), 'initiated_on': it.get('initiated_on'), 'subject': it.get('subject')}
        if it['kind'] == 'delegation':
            line.update({'delegator': it.get('delegator'), 'delegate': it.get('delegate'), 'from': it.get('from'), 'to': it.get('to')})
        else:
            line['awaiting'] = it.get('awaiting')
        lists.setdefault(who, []).append(line)
        by.setdefault(it['kind'], {}).setdefault(what, 0)
        by[it['kind']][what] += 1
        if what == 'carried':
            if it['kind'] == 'delegation':
                landing['task_delegation'].append({'id_key': wid, 'delegator_workday_id': it.get('delegator'), 'delegate_workday_id': it.get('delegate'),
                                                   'valid_from': max(_day(it.get('from')) or cutover, cutover).isoformat(),
                                                   'valid_to': it.get('to'), 'bp_types': None})
            else:
                bp_type, version, step = PROCESS[it['kind']]
                inst = _id('bp_instance', wid)
                landing['bp_instance'].append({'id': inst, 'bp_type': bp_type, 'bp_version': version, 'status': 'in_progress',
                                               'subject_workday_id': it.get('subject'), 'workday_id': wid,
                                               'input': {'workday_id': wid, 'workday_kind': it['kind']}, 'effective_date': cutover.isoformat()})
                landing['bp_task'].append({'id': _id('bp_task', wid), 'bp_instance_id': inst, 'step_key': step, 'step_type': 'approval',
                                           'status': 'open', 'assignee_workday_id': None if who == UNASSIGNED else who})
    listed = sum(len(v) for v in lists.values())
    report = {'cutover': cutover.isoformat(), 'target': target, 'source': doc.get('source'), 'extracted': len(items),
              'listed': listed, 'balanced': listed == len(items), 'managers': len([k for k in lists if k != UNASSIGNED]),
              'unassigned': len(lists.get(UNASSIGNED, [])), 'by_kind': by,
              'by_outcome': {o: sum(v.get(o, 0) for v in by.values()) for o in ('carried', 're_raise', 'closed')}}
    return report, lists, landing


def manager_list(lists, viewer):
    """What one manager sees: items awaiting them, delegations they gave or received, and the open approvals of a
    manager who delegated to them (a delegation still in force at cutover). Nothing else, from any list."""
    own = [x for x in lists.get(viewer, []) if viewer in (x.get('awaiting'), x.get('delegator'))]
    given_to_me = [x for who, items in lists.items() if who != viewer for x in items
                   if x['kind'] == 'delegation' and x.get('delegate') == viewer]
    covering = {x['delegator'] for x in given_to_me if x['outcome'] != 'closed'}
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
                a.out = store.root() / 'cutover' / a.run_id
            except store.StoreError as e:
                raise LocationError(str(e)) from None
        a.out = require_private(a.out, [doc.get('source') if isinstance(doc, dict) else None])
        report, lists, landing = plan(doc, _day(a.cutover) or dt.date.today(), a.target)
    except (LocationError, Refused) as e:
        print(f'cutover: {e}', file=sys.stderr)
        return 2
    (a.out / 'lists').mkdir(parents=True, exist_ok=True)
    a.out.chmod(0o700)
    for who, items in lists.items():
        name = hashlib.sha256(who.encode()).hexdigest()[:16] if who != UNASSIGNED else UNASSIGNED
        (a.out / 'lists' / f'{name}.json').write_text(json.dumps({'manager_workday_id': who, 'items': items}, indent=1) + '\n')
    (a.out / 'landing.json').write_text(json.dumps(landing, indent=1, sort_keys=True) + '\n')
    (a.out / 'report.json').write_text(json.dumps(report, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: report[k] for k in ('extracted', 'listed', 'balanced', 'by_outcome')}, sort_keys=True))
    return 0 if report['balanced'] else 1


if __name__ == '__main__':
    sys.exit(main())
