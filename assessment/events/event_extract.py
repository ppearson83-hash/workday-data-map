#!/usr/bin/env python3
"""ASM-025: shape connector extracts (WQL rows as JSONL) into the event tables the engine loads (engine.EXTRA).

One mapping file per table (mappings/<table>_wql.json) names the WQL data source and, for each input the shaper
understands (a role), the WQL field that holds it and the pull-plan field it stands for. The shaper reads only the
mapped fields of a row; everything else in the extract (amounts, comments, names) is never loaded, and a mapping that
names a table, a role or an output column outside the shape is refused.

    bp_step       from the event record source (businessProcessSteps): one row per event record, a true step, with
                  the step, who it waited on and its created and completed dates. From the transaction source
                  (businessProcessTransactions, the secondary mapping): one row per business process INSTANCE, not
                  per step; an open instance becomes its awaiting step, a finished one one whole-process row.
    period_close  one row per ledger period, open or closed as its latest status row says. From the period close
                  source (periodCloses, the secondary mapping): one row per period close event, with the period
                  end joined from the fiscal period lookup (ASM-029). The source has no period end of its own and
                  one is never made up: without the fiscal period read nothing is shaped, and what the source holds
                  is counted as context in the private detail file only.
    journal       one row per posted journal. Not shaped until a mapping names a posting date and a period field.
    time_block    no mapping yet (GAPS); nor account_reconciliation and project_plan (ASM-027).
    holiday       supplied by the customer as holidays.csv, never read from the tenant (ASM-027).

People: the only person reference that leaves this module is bp_step.approver, a key made with a private salt
(HMAC-SHA256, never the id). Every other person field is used to tell who a step waited on and then dropped, and
check_no_ids refuses tables in which a person id or name of the extract, or a worker id, survives in any cell.

A table may have two mappings: the primary one and a secondary one for another data source ("secondary": true). A
pull is shaped with the mapping of the data source it read (connector/run_events.py).

Lookups (mappings/lookups/, ASM-029) are reads beside a mapping, never tables: a "join" lookup gives one value per
instance id (a fiscal period's end date), which a role names with "join" instead of a field; a "prompt" lookup gives
the instance ids a run_value prompt is answered with (every company), named in the mapping's "prompt_lookups". The
ids are read from the tenant inside the run, so no file, request or log holds one.

qualify() marks what the shaped rows cannot support in the pack's results: on instance-level rows BP-02 is not
assessable, because an end-to-end duration is not a wait on a step; on step-level rows BP-06 is not assessable,
because rescinds and corrections belong to the transaction; and FIN-03 is not assessable from a source with no
period end (or, for the period close source, when the fiscal period read is missing).

The limits report (limits, limits_markdown) holds table, role and field names, types and fixed sentences only: no
value, count or name from the tenant. Stdlib only.
"""
import csv
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402

MAPPINGS = HERE / 'mappings'
ALIAS = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
SOURCE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(\([A-Za-z_][A-Za-z0-9_]*=[A-Za-z_][A-Za-z0-9_]*\))?$')
DATE = re.compile(r'^(\d{4}-\d{2}-\d{2})')
KEY = re.compile(r'^[a-z]-[0-9a-f]{20}$')
SALT = 'approver_salt'
WHOLE = 'Whole process (instance level)'
AWAITING = 'Awaiting action (step not read)'
NO_PROCESS = '(process type not read)'
STEP_UNNAMED = 'Step (name not read)'
OUTCOMES = ('approved', 'sent_back', 'rescinded', 'corrected', 'cancelled', 'open')
BP02, BP06, FIN03 = 'ASM-EV-BP-02', 'ASM-EV-BP-06', 'ASM-EV-FIN-03'
PROMPT_KINDS = ('window_start', 'window_end', 'run_value')
RUN_VALUE = re.compile(r'^[0-9a-f]{32}$')
LOOKUPS = MAPPINGS / 'lookups'
LOOKUP_KINDS = ('join', 'prompt')

# role: (kind, needed). kind says how the value is taken; a person is only ever compared or keyed, never written.
# type_label takes the label of an instance only (a type or a step definition), never free text that could hold a name.
ROLES = {
    'bp_step': {'id': ('text', True), 'initiated': ('date', True), 'status': ('label', True), 'completed': ('date', False),
                'process': ('type_label', False), 'awaiting_step': ('type_label', False), 'assigned': ('date', False),
                'rescinded_on': ('date', False), 'corrected': ('flag', False), 'sent_back': ('flag', False),
                'awaiting_persons': ('persons', False), 'subject': ('persons', False), 'managers': ('persons', False),
                'hr_partners': ('persons', False), 'finance_partners': ('persons', False)},
    'period_close': {'period': ('instance', True), 'status': ('label', True), 'updated': ('moment', True),
                     'period_end': ('date', True), 'company': ('type_label', False), 'ledger_type': ('type_label', False)},
    'journal': {'journal': ('id', True), 'source': ('label', True), 'posted': ('date', True), 'period': ('instance', True),
                'status': ('label', False)},
}
# A second way to shape a table, from another data source: a mapping picks it with "shape". Same rules as ROLES.
VARIANTS = {
    'bp_step': {'step': {
        'id': ('text', True), 'created': ('date', True), 'status': ('label', True), 'completed': ('date', False),
        'step': ('type_label', False), 'step_type': ('type_label', False), 'process': ('type_label', False),
        'instance': ('id', False), 'order': ('text', False), 'awaiting_roles': ('labels', False),
        'awaiting_persons': ('persons', False), 'assigned': ('persons', False), 'completed_by': ('persons', False)}},
    'period_close': {'close': {
        'id': ('text', False), 'period': ('instance', True), 'status': ('label', True), 'period_end': ('date', True),
        'completed': ('date', False), 'expected': ('date', False), 'company': ('type_label', False),
        'close_type': ('type_label', False)}},
}
GAPS = {'time_block': 'no mapping: the field list of a time block WQL source has not been read, and the map holds the '
                      'time block table as a stub. Its worker column is the worker id the engine joins on, so it '
                      'needs its own review before it is shaped',
        'account_reconciliation': 'no mapping: reconciliation certification status and due dates come from a report '
                                  '(account reconciliation status) whose field list has not been read; the catalogue '
                                  'has no table for them',
        'project_plan': 'no mapping: project revenue, cost, budget and estimate at completion come from project costing '
                        'reports whose field list has not been read; the catalogue tables are stubs',
        'holiday': 'not read from the tenant: the customer supplies their holiday calendar as holidays.csv in the store '
                   '(one date a line); without it waits count calendar days'}
LIMITS = {
    'bp_step': [
        'Instance level, not step level: the source returns one row per business process instance, so a finished '
        f'instance is one row named "{WHOLE}" from initiation to completion, with nobody named as waited on.',
        'An instance still in progress is one row for the step awaiting action. It starts at the assignment date when '
        'that field is read, otherwise at initiation, which overstates the wait on that step.',
        'Steps already completed inside an instance are not rows and step_order is blank. Unless both the awaiting '
        'step and its assignment date are read, the rows hold end-to-end durations only and BP-02 is reported as not '
        'assessable. When they are read, BP-02 still counts every finished instance end to end.',
        'The outcome is the transaction status, matched exactly against the statuses the mapping lists. An instance '
        'with a status the mapping does not list, or with none, is not loaded: it is never assumed approved.',
        'An instance that ended (rescinded, cancelled and so on) with no end date is kept with a zero-length '
        'duration, so BP-06 counts it and it never ages as if it were still waiting.',
        'waiting_on comes from comparing the awaiting persons with the manager, HR partner and subject fields of the '
        'row, then from the step name; when neither is read it is "other".',
        'absent_no_delegate is 0 on every row: absence and delegation reads are not in the pull.',
        'A step awaiting several people gets one approver key for the group, so people are under-counted, never '
        'over-counted.',
        'A read with a date window takes instances initiated inside it only: older instances are missing, including '
        'any that are still open, so the oldest waits are under-counted.',
    ],
    'period_close': [
        'The status rows are read as a history: the latest row of a period, by its update moment, says whether the '
        'period is closed, and its date is the close date. A period reopened and closed again shows the last close.',
        'A status counts as closed only when it equals a closed status of the mapping exactly.',
        'If the source holds one row per close activity group and not a history, a period whose last-updated group is '
        'closed reads as closed while another group is still open.',
        'One row per ledger period instance (with its company and ledger type when those are read); two periods with '
        'the same label are kept apart.',
    ],
    'journal': [
        'Only posted journals are loaded, one row per journal; a journal whose period is not in period_close is '
        'not loaded.',
        'The accounting date is not a posting date: it always falls inside the period, so it would hide every late '
        'journal. The table is not shaped until the mapping names a field for the day the journal was posted.',
    ],
}
VARIANT_LIMITS = {
    ('bp_step', 'step'): [
        'Step level: one row per event record of the source, from the day the record was created to the day it was '
        'completed (blank while it still awaits action). Ages are calendar days.',
        'The outcome is the status of the event record, matched exactly against the statuses the mapping lists. A '
        'record with a status the mapping does not list, or with none, is not loaded: it is never assumed approved '
        'and never assumed still waiting. Skipped and not-required steps are not listed, so they are not counted.',
        'A record whose step type the mapping lists as automated (initiation, service, integration and the like) is '
        'not loaded: nobody is waited on, and its zero wait would dilute the share of slow steps. When the step type '
        'is not read, automated records cannot be told apart and are counted.',
        'A record that ended with no completion date is not loaded: its wait cannot be measured.',
        'waiting_on comes from the awaiting roles of the record, then from its step type, and is "other" when '
        'neither says. The role names are compared only, never written.',
        'approver is one salted key for the people the record awaits, else the people it is assigned to, else the '
        'person who completed it. When none of those is read every approver is blank, and the split by step and '
        'owner is hidden (each row counts the people it waited on).',
        'step_order is the order of the step when the source gives a number; Workday often gives letters, and then '
        'it is blank.',
        'absent_no_delegate is 0 on every row: it needs the approved absence of the awaiting person over the wait '
        'as well as the delegation, and neither is in this read.',
        'The instance is the key of the business process transaction when that field is read; otherwise each record '
        'is its own instance. Send-backs are left out by the source unless asked for, and rescinds and corrections '
        'belong to the transaction, so BP-06 is reported as not assessable on these rows: it needs the transaction '
        'source.',
        'A read with a date window takes records created inside it only (and, when the source is prompted, last '
        'updated inside it): older records are missing, including any still awaiting action, so the oldest waits '
        'are under-counted.',
    ],
    ('period_close', 'close'): [
        'The period close source has no period end date of its own. The end date is joined from the fiscal period '
        'read (fiscalPeriods), on the id of the close event\'s fiscal period. A close event whose fiscal period is '
        'not in that read is not loaded. Without the fiscal period read no row is shaped and FIN-03 stays not '
        'assessable: a period end is never made up from the label of the period or from the expected completion '
        'date.',
        'One row per period close event, kept apart by its row key: one company\'s close of a period is one row, so '
        'a company with several close types counts each.',
        'The close date is the completion date of a complete close event; an incomplete one is open. Days are '
        'calendar days from the fiscal period end to that date.',
        'A status counts as complete only when it equals a closed status of the mapping exactly.',
        'When the read selects the expected completion date (a gated read does not: no plan field stands for it), the '
        'days from it to completion are counted as context in the private detail file only: lateness against the '
        'organisation\'s own plan, not the close cycle time, and given no colour.',
        'A gated read selects neither the company nor the close type, so two close events of one period are named by '
        'the period and a short salted key.',
        'The source answers only when prompted with a company. The run reads every company\'s id first (the '
        'company lookup) and reads the source once per company, up to the lookup\'s limit; no id is in this '
        'repository, a request file, a shaped table or the job log. A company whose read fails is missing from the '
        'rows, and FIN-03 then says it was measured on part of the companies.',
    ],
}
INSTANCE_ONLY = ('the business process rows are instance level: the awaiting step and its assignment date were not '
                 'read, so each row is an end-to-end duration and not a wait on a step')
MIXED_NOTE = ('finished instances count end to end (one row each); only instances still in progress are measured on '
              'their awaiting step')
WINDOW_NOTE = ('the read took only instances initiated inside its date window, so older instances are missing, '
               'including any still open')


STEP_NOTE = ('one row per event record, from the day it was created to the day it was completed, in calendar days; '
             'records with a status the mapping does not list (skipped and not-required steps among them) and '
             'steps of an automated type (when the step type is read) are not counted')
NO_APPROVER_NOTE = ('the people each step waited on were not read, so the split by step and owner is hidden')
STEP_GAP = ('the business process rows are event records, but the {what} not read, so a wait on a step cannot be '
            'measured')
STEP_NO_REWORK = ('the business process rows are event records (steps): the source leaves send-backs out unless asked, '
                  'and rescinds and corrections belong to the transaction, so the share of instances reworked needs '
                  'the transaction source')
NO_PERIOD_END = ('the source read for period close has no period end date field, and the close cycle time is the days '
                 'from period end to close. No period end is made up from the label of the period or from the expected '
                 'completion date; a fiscal period source with an end date has to be read and joined first')
NO_JOINED_END = ('no period close event read has a fiscal period that is in the fiscal period read, so no period end '
                 'could be joined and the close cycle time cannot be measured')
PARTIAL_NOTE = ('measured on part of the companies: a company\'s read of the period close source failed, or there were '
                'more companies than the company lookup reads')
NO_FISCAL_PERIODS = ('the period close source has no period end date of its own, and the fiscal period read that gives '
                     'each period its end date is not in the pull; no period end is made up, so the close cycle time '
                     'cannot be measured')


class Refused(Exception):
    pass


# ---------------------------------------------------------------- mappings ---------------------------------------

def roles(mapping):
    """The inputs the shaper of this mapping understands: the table's own, or those of the shape it names."""
    return VARIANTS[mapping['table']][mapping['shape']] if mapping.get('shape') else ROLES[mapping['table']]


def load_mapping(path):
    """A mapping, checked against the shape: a known table, known roles only, plain WQL names, known outputs."""
    path = Path(path)
    m = json.loads(path.read_text())
    table, bad = m.get('table'), []
    if table not in ROLES or table not in engine.EXTRA:
        raise ValueError(f'mapping {path.name}: table must be one of {sorted(ROLES)}')
    if m.get('shape') is not None and m['shape'] not in VARIANTS.get(table, {}):
        raise ValueError(f"mapping {path.name}: shape must be one of {sorted(VARIANTS.get(table, {}))}, or left out")
    known, named = roles(m), m.get('fields') or {}
    bad += [r for r in named if r not in known] + [r for r in known if r not in named]
    for r, spec in named.items():
        f = spec.get('field')
        if f is not None and not ALIAS.match(str(f)):
            bad.append(r)
        if spec.get('join') is not None and (f is not None or known.get(r, ('',))[0] != 'date'
                                             or (load_lookups().get(spec['join']) or {}).get('kind') != 'join'):
            bad.append(r)       # a joined role names no field of its own, takes a date, and names a join lookup
    if bad or not SOURCE.match(str(m.get('data_source', ''))):
        raise ValueError(f'mapping {path.name}: every role of {table} needs an entry with a WQL field alias (or field '
                         f'null), no other role may be named, and data_source must be a WQL source: {sorted(set(bad))}')
    if m.get('where_field') is not None and not ALIAS.match(str(m['where_field'])):
        raise ValueError(f'mapping {path.name}: where_field must be a WQL field alias')
    for name, allowed in (('outcomes', OUTCOMES), ('step_roles', engine.WAITING_ON)):
        for rule in m.get(name) or []:
            if not (isinstance(rule, list) and len(rule) == 2 and isinstance(rule[0], str) and rule[1] in allowed):
                raise ValueError(f'mapping {path.name}: each of {name} is [text, value] with a value the engine knows')
    prompts = m.get('prompts') or []
    if not all(isinstance(p, list) and len(p) == 2 and ALIAS.match(str(p[0])) and p[1] in PROMPT_KINDS for p in prompts) \
            or (prompts and '(' in m['data_source']):
        raise ValueError(f'mapping {path.name}: each of prompts is [prompt alias, one of {list(PROMPT_KINDS)}], on a '
                         'plain data source')
    if any(k != 'run_value' for _, k in prompts) and not (m.get('where_field') and m.get('since_days')):
        raise ValueError(f'mapping {path.name}: a window prompt needs where_field and since_days')
    run_values = {a for a, k in prompts if k == 'run_value'}
    pl = m.get('prompt_lookups') or {}
    if not isinstance(pl, dict) or any(a not in run_values or (load_lookups().get(n) or {}).get('kind') != 'prompt'
                                       for a, n in pl.items()):
        raise ValueError(f'mapping {path.name}: prompt_lookups maps a run_value prompt to a prompt lookup')
    if not isinstance(m.get('secondary', False), bool):
        raise ValueError(f'mapping {path.name}: secondary is true or false')
    for name in ('closed_statuses', 'posted_statuses', 'manual_sources', 'automated_step_types'):
        if not all(isinstance(x, str) and x for x in m.get(name) or []):
            raise ValueError(f'mapping {path.name}: {name} is a list of texts')
    if not isinstance(m.get('scope', ''), str) or not re.fullmatch(r"[A-Za-z0-9 ,.:;'()/-]{0,300}", m.get('scope', '')):
        raise ValueError(f'mapping {path.name}: scope is one plain sentence')
    return m


def load_all(folder=MAPPINGS):
    """Every mapping of the folder. A table has one primary mapping and may have secondary ones, each for another
    data source; two mappings may not name the same data source."""
    out = [load_mapping(p) for p in sorted(Path(folder).glob('*.json'))]
    sources = [m['data_source'].split('(')[0] for m in out]
    if len(set(sources)) != len(sources):
        raise ValueError('two mappings name the same data source')
    for t in {m['table'] for m in out}:
        if sum(not m.get('secondary') for m in out if m['table'] == t) != 1:
            raise ValueError(f'{t} needs exactly one primary mapping (every other one says "secondary": true)')
    return out


def load_mappings(folder=MAPPINGS):
    """{table: its primary mapping}."""
    return {m['table']: m for m in load_all(folder) if not m.get('secondary')}


def load_lookup(path):
    """A lookup (ASM-029), checked: a plain WQL source with no prompt, a key field, and for a join the value field
    and the plan field it stands for; for a prompt, the most ids a run may take."""
    path = Path(path)
    lk = json.loads(path.read_text())
    ok = (lk.get('kind') in LOOKUP_KINDS and ALIAS.match(str(lk.get('data_source', ''))) and ALIAS.match(str(lk.get('key', '')))
          and isinstance(lk.get('scope'), str) and re.fullmatch(r"[A-Za-z0-9 ,.:;'()/-]{1,300}", lk['scope']))
    if ok and lk['kind'] == 'join':
        ok = bool(ALIAS.match(str(lk.get('value', ''))) and isinstance(lk.get('stands_for'), str) and lk['stands_for'])
    elif ok:
        ok = isinstance(lk.get('max_values'), int) and not isinstance(lk['max_values'], bool) and 1 <= lk['max_values'] <= 500
    if not ok:
        raise ValueError(f'lookup {path.name}: kind join or prompt, a plain WQL data source, a key field, a plain scope, '
                         'and value and stands_for (join) or max_values from 1 to 500 (prompt)')
    return lk


_LOOKUPS = {}


def load_lookups(folder=LOOKUPS):
    """{name: lookup} for every file of the lookups folder (the file name without .json is the name)."""
    folder = Path(folder)
    if folder not in _LOOKUPS:
        _LOOKUPS[folder] = {p.stem: load_lookup(p) for p in sorted(folder.glob('*.json'))}
    return _LOOKUPS[folder]


def joins_of(mapping):
    """{role: join lookup name} for the roles of a mapping that are joined instead of read."""
    return {r: s['join'] for r, s in mapping['fields'].items() if s.get('join')}


def lookups_of(mapping):
    """The names of every lookup a gated read of this mapping needs: its joins, then its prompt lookups."""
    names = list(joins_of(mapping).values()) + list((mapping.get('prompt_lookups') or {}).values())
    return list(dict.fromkeys(names))


def lookup_fields(lk):
    return [lk['key']] + ([lk['value']] if lk['kind'] == 'join' else [])


def lookup_query(lk):
    return f"SELECT {', '.join(lookup_fields(lk))} FROM {lk['data_source']}"


def lookup_scope(lk):
    """The read of a lookup in plain sentences, for the staff notice and the preview."""
    use = ('the key the other read is joined on, never written to a table' if lk['kind'] == 'join' else
           f"used as the prompt of the next read, once each and at most {lk['max_values']}, never written to a table")
    named = [f"{lk['key']} (Workday's id of the record, {use})"] + lookup_fields(lk)[1:]
    return [f"Workday data source {lk['data_source']}: {lk['scope']}.", f"Fields selected, and no others: {', '.join(named)}."]


def read_lookup(rows, lk):
    """A join lookup: {instance id: date}, ids that are not instance ids and values that are not dates left out. A
    prompt lookup: (the sorted instance ids, at most max_values; whether there were more)."""
    if lk['kind'] == 'join':
        out = {}
        for r in rows:
            k, v = _text(r.get(lk['key'])), _date(r.get(lk['value']))
            if k and RUN_VALUE.fullmatch(k) and v:
                out[k] = v
        return out
    ids = sorted({k for k in (_text(r.get(lk['key'])) for r in rows) if k and RUN_VALUE.fullmatch(k)})
    return ids[:lk['max_values']], len(ids) > lk['max_values']


def fields(mapping, plan_fields=None):
    """The WQL fields a read selects, once each. With plan_fields (a gated pull), only fields that stand for a field
    of the pull plan, plus the row key: the query selects nothing the staff notice does not list."""
    out = []
    for role, spec in mapping['fields'].items():
        f = spec.get('field')
        if not f or f in out:
            continue
        if plan_fields is not None and spec.get('stands_for') not in plan_fields and not spec.get('row_key'):
            continue
        out.append(f)
    return out


def outside_plan(mapping, plan_fields):
    """Needed roles a gated pull could not read, because the plan names no field for them."""
    got = set(fields(mapping, plan_fields))
    lks = load_lookups()
    return sorted(r for r, (_, needed) in roles(mapping).items()
                  if needed and mapping['fields'][r].get('field') not in got
                  and not (mapping['fields'][r].get('join') and lks[mapping['fields'][r]['join']]['stands_for'] in plan_fields))


def _since(mapping, today=None):
    if mapping.get('where_field') and mapping.get('since_days'):
        return ((today or dt.date.today()) - dt.timedelta(days=int(mapping['since_days']))).isoformat()
    return None


def prompts(mapping, today=None, values=None):
    """[(prompt alias, value)] for the prompts the data source answers to. A window prompt takes the start of the
    mapping's date window, or the day after today. A run_value prompt (a company, say) is a tenant's own instance
    id: the run supplies it in values, it is never in a mapping, and without it the read is refused."""
    out = []
    for alias, kind in mapping.get('prompts') or []:
        if kind == 'window_start':
            value = f'{_since(mapping, today)}T00:00:00Z'
        elif kind == 'window_end':
            value = f"{(today or dt.date.today()) + dt.timedelta(days=1)}T00:00:00Z"
        else:
            value = str((values or {}).get(alias, ''))
            if not RUN_VALUE.fullmatch(value):
                raise Refused(f'the data source needs a value for its prompt {alias}: an instance id of the tenant, '
                              'which the run supplies and no file of the repository holds')
        out.append((alias, value))
    return out


def query(mapping, plan_fields=None, today=None, values=None):
    """The one WQL query for this mapping: named fields only, with the prompts the source needs and the mapping's
    date window when it has one."""
    given = ', '.join(f'{a} = "{v}"' for a, v in prompts(mapping, today, values))
    q = f"SELECT {', '.join(fields(mapping, plan_fields))} FROM {mapping['data_source']}" + (f'({given})' if given else '')
    since = _since(mapping, today)
    return q + (f" WHERE {mapping['where_field']} >= \"{since}\"" if since else '')


def scope(mapping, plan_fields=None, today=None):
    """What a gated read of this mapping really takes, in plain sentences for the staff notice and the preview: the
    data source and whose rows, every field selected (the row key named as such) and the field it filters on."""
    sel = fields(mapping, plan_fields)
    keys = {s['field'] for s in mapping['fields'].values() if s.get('row_key')}
    named = [f"{f} (the row key: Workday's id of the record, replaced by a salted key before a table is stored)"
             if f in keys else f for f in sel]
    out = [f"Workday data source {mapping['data_source'].split('(')[0]}: {mapping.get('scope') or 'every row it returns'}.",
           f"Fields selected, and no others: {', '.join(named)}."]
    # A field with a notice sentence (SEC-043: the awaiting roles) is stated on its own line, as security worded it.
    out += [s['notice'] for s in mapping['fields'].values() if s.get('notice') and s.get('field') in sel]
    since = _since(mapping, today)
    if since:
        out.append(f"Filtered on {mapping['where_field']} (not selected): rows on or after {since} only.")
    asked = [a for a, k in mapping.get('prompts') or [] if k != 'run_value']
    if asked:
        out.append(f"Prompted with {' and '.join(asked)} (not selected): records last updated from {since} to the "
                   'day of the read only.')
    return out


# ---------------------------------------------------------------- taking a value ----------------------------------

def _text(v):
    if isinstance(v, bool) or v is None or isinstance(v, (dict, list)):
        return None
    s = re.sub(r'[\t\r\n]+', ' ', str(v)).strip()
    return s or None


def _one(v):
    if isinstance(v, list):
        v = v[0] if v else None
    return v


def _label(v):
    v = _one(v)
    return _text(v.get('descriptor')) if isinstance(v, dict) else _text(v)


def _type_label(v):
    v = _one(v)
    return _text(v.get('descriptor')) if isinstance(v, dict) else None


def _instance(v):
    """(id, label) of an instance; a plain text is a label with no id."""
    v = _one(v)
    got = (_text(v.get('id')), _text(v.get('descriptor'))) if isinstance(v, dict) else (None, _text(v))
    return got if any(got) else None


def _labels(v):
    """The labels of a list of instances (role names, say): compared only, never written to a table."""
    items = v if isinstance(v, list) else [v]
    return sorted({n for n in (_label(i) for i in items) if n})


def _ids(v):
    """The ids of an instance, a list of instances or a plain id. Descriptors (names) are never taken."""
    items = v if isinstance(v, list) else [v]
    out = [(_text(i.get('id')) if isinstance(i, dict) else _text(i)) for i in items]
    return sorted({i for i in out if i})


def _names(v):
    items = v if isinstance(v, list) else [v]
    return {n for n in (_text(i.get('descriptor')) for i in items if isinstance(i, dict)) if n}


def _date(v):
    m = DATE.match(_text(v) or '')
    return m.group(1) if m else None


def _moment(v):
    """A date or date-time as written (ISO text sorts in time order), or nothing."""
    s = _text(v) or ''
    return s if DATE.match(s) else None


def _flag(v):
    if isinstance(v, bool):
        return v
    return (_text(v) or '').lower() in ('1', 'true', 'yes', 'y')


TAKE = {'text': _text, 'label': _label, 'type_label': _type_label, 'labels': _labels, 'instance': _instance, 'date': _date,
        'moment': _moment, 'flag': _flag, 'persons': _ids, 'id': lambda v: (_ids(v) or [None])[0]}


def _source_type(v):
    if v is None or v == '' or v == []:
        return None
    if isinstance(v, bool):
        return 'boolean'
    if isinstance(v, (int, float)):
        return 'number'
    if isinstance(v, list):
        return 'list of ' + (_source_type(v[0]) or 'nothing') + 's'
    if isinstance(v, dict):
        return 'currency amount' if 'value' in v and 'descriptor' not in v else 'instance'
    return 'date' if DATE.match(str(v).strip()) else 'text'


def _norm(text):
    return re.sub(r'\s+', ' ', text or '').strip().lower()


def _exact(rules, text, default=None):
    """The value of the [text, value] rule whose text IS the label (case and spacing aside). Never a part of it:
    "Incomplete" is not "complete" and "Not Closed" is not "closed"."""
    low = _norm(text)
    for needle, value in rules or []:
        if _norm(needle) == low:
            return value
    return default


def _is(texts, text):
    return _norm(text) in {_norm(t) for t in texts or []}


def _contains(rules, text, default):
    """Step names differ per tenant, so a role word inside the name decides who the step waits on."""
    low = _norm(text)
    for needle, value in rules or []:
        if _norm(needle) in low:
            return value
    return default


class _Reader:
    """Takes mapped roles from raw rows and remembers, per role, whether the field came back, as what type, and
    whether any value could be read from it."""

    def __init__(self, mapping):
        self.mapping, self.table, self.roles = mapping, mapping['table'], roles(mapping)
        self.seen = {r: set() for r in self.roles}
        self.filled = {r: False for r in self.roles}
        self.mapped = {s['field'] for s in mapping['fields'].values() if s.get('field')}
        self.unread, self.person_ids, self.person_names = set(), set(), set()
        self.dropped, self.kept, self.names, self.context = {}, {}, {}, None

    def take(self, raw):
        self.unread |= set(raw) - self.mapped
        out = {}
        for role, (kind, _) in self.roles.items():
            f = self.mapping['fields'][role].get('field')
            rv = raw.get(f) if f else None
            st = _source_type(rv)
            if st:
                self.seen[role].add(st)
            out[role] = TAKE[kind](rv)
            if out[role] not in (None, [], False):
                self.filled[role] = True
            if kind == 'persons':
                self.person_ids |= set(out[role])
                self.person_names |= _names(rv)
        return out

    def drop(self, why):
        self.dropped[why] = self.dropped.get(why, 0) + 1

    def keep(self, why):
        self.kept[why] = self.kept.get(why, 0) + 1

    def problem(self):
        """Why the table cannot be shaped honestly from this extract, in fixed words, or None."""
        needed = [r for r, (_, n) in self.roles.items() if n]
        absent = sorted(r for r in needed if not self.seen[r])
        if absent:
            return f"the extract holds nothing for: {', '.join(absent)}"
        unread = sorted(r for r in needed if not self.filled[r])
        if unread:
            return f"a value arrived but none could be read as the type the shape needs for: {', '.join(unread)}"
        return None


# ---------------------------------------------------------------- the salt and the keys ---------------------------

def load_salt(folder):
    """The private salt for approver and instance keys: 64 hex characters in <folder>/approver_salt, written whole
    or not at all with mode 0600 (the differencing guard's pattern). Refused if anyone else can read the file or
    the folder it is in."""
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.stat().st_mode & 0o077:
        raise Refused('the folder of the approver salt is open to others; it must be mode 0700')
    path = folder / SALT
    if not path.exists():
        tmp = path.with_name(f'.{SALT}.{secrets.token_hex(8)}')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(secrets.token_hex(32))
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp)
    text = path.read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{64}', text):
        raise Refused('the approver salt is damaged; delete the shaped event tables and the salt, then shape again')
    if path.stat().st_mode & 0o077:
        raise Refused('the approver salt is readable by others; it must be mode 0600')
    return text


def key(salt, value, prefix='a'):
    """A pseudonymous key: HMAC-SHA256 under the private salt over the kind of key and the id, cut to 20 hex
    characters. Never the id itself; the same id keyed as an approver and as an instance gives unrelated keys."""
    if not re.fullmatch(r'[0-9a-f]{64}', salt or '') or not re.fullmatch(r'[a-z]', prefix):
        raise Refused('a key needs the private salt (64 hex characters) and a one-letter kind')
    return f'{prefix}-' + hmac.new(bytes.fromhex(salt), f'{prefix}:{value}'.encode(), hashlib.sha256).hexdigest()[:20]


# ---------------------------------------------------------------- the shapers ------------------------------------

def shape_bp_step(raw_rows, mapping, salt):
    rd = _Reader(mapping)
    rows, seen = [], set()
    for raw in raw_rows:
        v = rd.take(raw)
        if v['id'] is None or v['initiated'] is None:
            rd.drop('no_id' if v['id'] is None else 'no_start')
            continue
        if v['id'] in seen:
            rd.drop('repeated_id')
            continue
        seen.add(v['id'])
        outcome = 'rescinded' if v['rescinded_on'] else _exact(mapping.get('outcomes'), v['status'])
        if outcome is None:
            rd.drop('status_not_in_the_mapping')      # never assumed approved, never assumed still waiting
            continue
        if v['corrected'] and outcome == 'approved':
            outcome = 'corrected'
        elif v['sent_back'] and outcome in ('approved', 'open'):
            outcome = 'sent_back'
        still_waiting = outcome in ('open', 'sent_back') and not v['completed']
        row = {'process': v['process'] or NO_PROCESS, 'instance': key(salt, v['id'], 'i'), 'step_order': None,
               'absent_no_delegate': 0, 'outcome': outcome}
        if still_waiting:
            who = set(v['awaiting_persons'])
            by_person = ('employee' if who & set(v['subject']) else 'manager' if who & set(v['managers']) else
                         'hr_partner' if who & set(v['hr_partners']) else
                         'finance_partner' if who & set(v['finance_partners']) else None)
            row.update(step=v['awaiting_step'] or AWAITING, started=v['assigned'] or v['initiated'], completed='',
                       waiting_on=by_person or _contains(mapping.get('step_roles'), v['awaiting_step'], 'other'),
                       approver=key(salt, next(iter(who))) if len(who) == 1 else None)   # one person or none, never a set
        else:
            end = v['completed'] or v['rescinded_on']
            if not end:
                rd.keep('ended_with_no_end_date_as_zero_length')
                end = v['initiated']
            row.update(step=WHOLE, started=v['initiated'], completed=max(end, v['initiated']), waiting_on='other',
                       approver=None)
        rows.append({c: row[c] for c in engine.EXTRA['bp_step']})
    return rows, rd


def _number(text):
    return (int(float(text)) if float(text) == int(float(text)) else float(text)) \
        if re.fullmatch(r'\d+(\.\d+)?', text or '') else None


def shape_bp_events(raw_rows, mapping, salt):
    """Step level: one row per event record (the "step" shape). Nothing is assumed: a status the mapping does not
    list is not loaded, an automated step is nobody's wait, and an ended record with no end date has no duration."""
    rd = _Reader(mapping)
    rows, seen = [], set()
    for raw in raw_rows:
        v = rd.take(raw)
        if v['id'] is None or v['created'] is None:
            rd.drop('no_id' if v['id'] is None else 'no_start')
            continue
        if v['id'] in seen:                      # the source may return a record more than once
            rd.drop('repeated_id')
            continue
        seen.add(v['id'])
        if _is(mapping.get('automated_step_types'), v['step_type']):
            rd.drop('automated_step_type')
            continue
        outcome = _exact(mapping.get('outcomes'), v['status'])
        if outcome is None:
            rd.drop('status_not_in_the_mapping')      # never assumed approved, never assumed still waiting
            continue
        if not v['completed'] and outcome != 'open':      # a sent-back record has ended; only an open one still waits
            rd.drop('ended_with_no_end_date')
            continue
        who = v['awaiting_persons'] or v['assigned'] or v['completed_by']
        # SEC-043: a role that was read but matches no word is 'other'; the step type is used only when none was read.
        by_role = _contains(mapping.get('step_roles'), ' / '.join(v['awaiting_roles']), 'other') \
            if v['awaiting_roles'] else None
        rows.append({'process': v['process'] or NO_PROCESS, 'instance': key(salt, v['instance'] or v['id'], 'i'),
                     'step': v['step'] or v['step_type'] or STEP_UNNAMED, 'step_order': _number(v['order']),
                     # roles, then the step type; a step label names a definition ("Finance step b"), not a role
                     'waiting_on': by_role or _contains(mapping.get('step_roles'), v['step_type'], 'other'),
                     # one person or none: a key for a set of people would let n count sets, not people (MIN_COHORT)
                     'approver': key(salt, who[0]) if len(who) == 1 else None, 'absent_no_delegate': 0,
                     'started': v['created'], 'completed': max(v['completed'], v['created']) if v['completed'] else '',
                     'outcome': outcome})
    return [{c: r[c] for c in engine.EXTRA['bp_step']} for r in rows], rd


def shape_period_closes(raw_rows, mapping, salt, joins=None):
    """The "close" shape: one row per period close event that has a period end. The period close source has none:
    its mapping joins it from the fiscal period lookup (joins: {lookup name: {fiscal period id: end date}}). Without
    that lookup nothing is shaped; the reader still counts, for the private detail file only, what the source does
    hold (rd.context). The lateness against the expected completion date is context: it is not the close cycle time
    and never becomes period_end."""
    rd = _Reader(mapping)
    jn = mapping['fields']['period_end'].get('join')
    ends = (joins or {}).get(jn) if jn else None
    seen, rows, late = {}, [], []
    ctx = {'period_close_events': 0, 'complete': 0, 'complete_after_the_expected_date': 0, 'not_complete': 0}
    for raw in raw_rows:
        v = rd.take(raw)
        if v['period'] is None:
            rd.drop('no_period')
            continue
        done = _is(mapping.get('closed_statuses'), v['status']) and bool(v['completed'])
        ctx['period_close_events'] += 1
        ctx['complete' if done else 'not_complete'] += 1
        if done and v['expected']:
            days = (dt.date.fromisoformat(v['completed']) - dt.date.fromisoformat(v['expected'])).days
            late.append(days)
            ctx['complete_after_the_expected_date'] += days > 0
        if ends is not None:
            v['period_end'] = ends.get(v['period'][0]) if v['period'][0] else None
            if v['period_end']:
                rd.seen['period_end'].add('date (joined)')
                rd.filled['period_end'] = True
        if not v['period_end']:
            rd.drop('no_period_end' if ends is None else 'period_not_in_the_fiscal_period_read')
            continue
        # a period with no label is named by a salted key of its id, never by the id
        label = v['period'][1] or key(salt, v['period'][0], 'p')
        name = ' / '.join(x for x in (v['company'], v['close_type'], label) if x)
        k = (v['company'] or '', v['close_type'] or '', v['period'][0] or '', v['period'][1] or '', v['id'] or '')
        if k in seen:
            rd.drop('repeated_period')
            continue
        seen[k] = name
        rows.append({'period': name, 'period_end': v['period_end'], 'closed': v['completed'] if done else ''})
    ctx['average_days_from_expected_completion_to_completion'] = round(sum(late) / len(late), 1) if late else None
    rd.context = ctx
    names = [r['period'] for r in rows]
    for r, k in zip(rows, seen):                 # two closes with one label stay two rows
        if names.count(r['period']) > 1:
            r['period'] = f"{r['period']} #{key(salt, '|'.join(k), 'p')[2:10]}"
        if k[2]:
            rd.names.setdefault(k[2], r['period'])     # a journal's period, looked up by id (one name per period)
    return rows, rd


def shape_period_close(raw_rows, mapping, salt):
    rd = _Reader(mapping)
    periods = {}
    for raw in raw_rows:
        v = rd.take(raw)
        if v['period'] is None:
            rd.drop('no_period')
            continue
        k = (v['company'] or '', v['ledger_type'] or '', v['period'][0] or '', v['period'][1] or '')
        p = periods.setdefault(k, {'end': None, 'log': []})
        p['end'] = p['end'] or v['period_end']
        p['log'].append((v['updated'] or '', _is(mapping.get('closed_statuses'), v['status'])))
    labels = {}
    for k in periods:
        labels.setdefault(' / '.join(x for x in (k[0], k[1], k[3] or k[2]) if x), []).append(k)
    rows = []
    for label in sorted(labels):
        for k in sorted(labels[label]):
            p = periods[k]
            name = label if len(labels[label]) == 1 else f"{label} #{key(salt, '|'.join(k), 'p')[2:10]}"
            if not p['end']:
                rd.drop('no_period_end')
                continue
            if k[2]:
                rd.names[k[2]] = name
            rd.names.setdefault(('label', k[3]), name)
            last = max(m for m, _ in p['log'])
            closed = bool(last) and all(c for m, c in p['log'] if m == last)   # the latest status row decides
            rows.append({'period': name, 'period_end': p['end'], 'closed': last[:10] if closed else ''})
    return rows, rd


def shape_journal(raw_rows, mapping, salt, period_names=None):
    rd = _Reader(mapping)
    rows, seen = [], set()
    names = period_names or {}
    for raw in raw_rows:
        v = rd.take(raw)
        if v['journal'] is None or v['posted'] is None or v['period'] is None:
            rd.drop('no_id_posting_date_or_period')
            continue
        if v['status'] is not None and not _is(mapping.get('posted_statuses'), v['status']):
            rd.drop('not_posted')
            continue
        if v['journal'] in seen:        # journal lines repeat their journal: one row per journal
            continue
        seen.add(v['journal'])
        pid, plabel = v['period']
        period = names.get(pid) if pid else names.get(('label', plabel))
        if period is None:
            rd.drop('period_not_in_period_close')
            continue
        rows.append({'journal': key(salt, v['journal'], 'j'), 'period': period, 'posted': v['posted'],
                     'source': 'manual' if _is(mapping.get('manual_sources'), v['source']) else 'system'})
    return rows, rd


SHAPERS = {('bp_step', None): shape_bp_step, ('bp_step', 'step'): shape_bp_events,
           ('period_close', None): shape_period_close, ('period_close', 'close'): shape_period_closes}


def shape(extracts, mappings, salt, worker_ids=(), joins=None):
    """extracts: {table: raw rows}; mappings: {table: the mapping of the data source that extract was read from}.
    Returns (tables, observed). tables holds only the tables that could be shaped; observed[table] = {'state',
    'reason', 'reader', 'grain', 'instance_only', 'step_gap'} for the limits report, qualify() and the private
    detail file. joins: {join lookup name: what read_lookup gave} for the roles a mapping joins (ASM-029)."""
    tables, observed, joins = {}, {}, joins or {}
    for table in ROLES:                    # period_close before journal: a journal's period is looked up there
        m = mappings.get(table)
        o = observed[table] = {'state': 'not read', 'reason': 'no extract for this table in the store', 'reader': None}
        if m is None or table not in extracts:
            continue
        o['grain'] = m.get('shape') or {'bp_step': 'instance'}.get(table)
        unnamed = sorted(r for r, (_, needed) in roles(m).items() if needed and not m['fields'][r].get('field')
                         and m['fields'][r].get('join') not in joins)
        if unnamed:
            o.update(state='not shaped', reason=f"the mapping names no field for: {', '.join(unnamed)}")
            if table == 'period_close' and unnamed == ['period_end']:
                o['reason'] = NO_FISCAL_PERIODS if m['fields']['period_end'].get('join') else NO_PERIOD_END
                if o['grain'] == 'close':            # what the source does hold, for the private detail file only
                    o['reader'] = shape_period_closes(extracts[table], m, salt)[1]
            continue
        extra = {}
        if table == 'journal':
            if 'period_close' not in tables:
                o.update(state='not shaped', reason='period_close was not shaped, and every journal needs its period there')
                continue
            rows, rd = shape_journal(extracts[table], m, salt, observed['period_close']['reader'].names)
        else:
            extra = {'joins': joins} if (table, m.get('shape')) == ('period_close', 'close') else {}
            rows, rd = SHAPERS[table, m.get('shape')](extracts[table], m, salt, **extra)
        o['reader'] = rd
        why = rd.problem() or (None if rows else 'no row of the extract could be shaped')
        if extra and why == "the extract holds nothing for: period_end" and rd.filled['period']:
            why = NO_JOINED_END
        if why:
            o.update(state='not shaped', reason=why)
            continue
        tables[table] = rows
        o.update(state='shaped', reason=None)
        if o['grain'] == 'step':
            missing = [w for w, got in (('step and its type were', rd.filled['step'] or rd.filled['step_type']),
                                        ('completion dates were', rd.filled['completed'])) if not got]
            o.update(instance_only=False, step_gap=STEP_GAP.format(what=missing[0]) if missing else None,
                     approver_read=any(rd.filled[r] for r in ('awaiting_persons', 'assigned', 'completed_by')))
        elif table == 'bp_step':
            o['instance_only'] = not (rd.filled['awaiting_step'] and rd.filled['assigned'])
    ids, names = set(worker_ids), set()
    for o in observed.values():
        if o['reader']:
            ids |= o['reader'].person_ids
            names |= o['reader'].person_names
    check_no_ids(tables, ids, names)
    return tables, observed


def _plain_cell(x):
    """A cell this module made itself (a key, a date, a number): nothing a person's id or name could sit inside."""
    s = str(x)
    return bool(KEY.match(s) or re.fullmatch(r'\d{4}-\d{2}-\d{2}|\d+(\.\d+)?', s))


def check_no_ids(tables, ids, names=()):
    """Refuse tables in which a person survives: a cell that is a person or worker id, a label that holds one as a
    word ("Approval by Jane Doe (EMP123)"), or a label that holds the name of a person seen in a person field.
    Ids and names under four characters are matched as whole cells only (a one-digit id is in every date)."""
    ids = {str(i) for i in ids if i not in (None, '')}
    long_ids = {i.lower() for i in ids if len(i) >= 4}
    low_names = {_norm(n) for n in names if len(_norm(n)) >= 4}
    for table, rows in tables.items():
        cols = engine.EXTRA[table]
        cells = set()
        for r in rows:
            if set(r) != set(cols):
                raise Refused(f'{table}: a row holds columns outside the shape')
            cells |= {str(x) for x in r.values() if x not in (None, '')}
        if ids & cells:
            raise Refused(f'{table}: a person id survived shaping; nothing was written')
        for cell in (c for c in cells if not _plain_cell(c)):
            low = cell.lower()
            words = set(re.split(r'[^a-z0-9_-]+', low)) | set(re.split(r'[^a-z0-9]+', low))
            if long_ids & words:
                raise Refused(f'{table}: a person id survived shaping inside a label; nothing was written')
            if any(n in _norm(cell) for n in low_names):
                raise Refused(f"{table}: a person's name survived shaping inside a label; nothing was written")


# ---------------------------------------------------------------- what the rows can support -----------------------

def _not_assessable(r, why):
    r.update(metric=None, status='not_assessable', detail=[], note=why)
    for k in ('suppressed_groups', 'evidence', 'evidence_count', 'evidence_detail'):
        r.pop(k, None)


def qualify(res, observed, windowed=(), partial=()):
    """Mark in the pack's results what the shaped rows cannot support. On instance-level rows BP-02 is not
    assessable: its thresholds are for a wait on a step, and an end-to-end duration against them would be a false
    red, amber or green. BP-06 counts instances and stands. On step-level rows (event records) it is the other way
    round: BP-02 has its figure when the step and its dates were read, and BP-06 is not assessable, because the
    source leaves send-backs out and rescinds and corrections belong to the transaction. FIN-03 is not assessable
    from the period close source, which has no period end. windowed: tables whose read had a date window."""
    pc = observed.get('period_close') or {}
    if pc.get('state') == 'not shaped':          # read, but nothing honest could be shaped: say why on the check
        for r in res['results']:
            if r['id'] == FIN03:
                _not_assessable(r, pc.get('reason') or NO_PERIOD_END)
    elif pc.get('state') == 'shaped' and 'period_close' in partial:
        for r in res['results']:
            if r['id'] == FIN03:
                r['note'] = '; '.join(x for x in (r.get('note'), PARTIAL_NOTE) if x)
    o = observed.get('bp_step') or {}
    if o.get('state') != 'shaped':
        return res
    window = [WINDOW_NOTE] if 'bp_step' in windowed else []
    for r in res['results']:
        if o.get('grain') == 'step':
            if r['id'] == BP06:
                _not_assessable(r, STEP_NO_REWORK)
            elif r['id'] == BP02 and o.get('step_gap'):
                _not_assessable(r, o['step_gap'])
            elif r['id'] == BP02 and r.get('status') != 'not_assessable':
                r['note'] = '; '.join(x for x in (r.get('note'), STEP_NOTE, None if o.get('approver_read') else NO_APPROVER_NOTE,
                                                  *window) if x)
        elif r['id'] == BP02 and o.get('instance_only'):
            r.update(metric=None, status='not_assessable', detail=[], note=INSTANCE_ONLY)
            for k in ('suppressed_groups', 'evidence', 'evidence_count', 'evidence_detail'):
                r.pop(k, None)
        elif r['id'] == BP02 and r.get('status') != 'not_assessable':
            r['note'] = '; '.join(x for x in (r.get('note'), MIXED_NOTE, *window) if x)
        elif r['id'] == BP06 and window and r.get('status') != 'not_assessable':
            r['note'] = '; '.join(x for x in (r.get('note'), *window) if x)
    return res


# ---------------------------------------------------------------- files ------------------------------------------

def read_jsonl(path):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def write_table(table, rows, path):
    """One table as TSV (mode 0600) with exactly the engine's columns, in order."""
    cols = engine.EXTRA[table]
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, cols, delimiter='\t', lineterminator='\n')
        w.writeheader()
        for r in rows:
            if set(r) != set(cols):
                raise Refused(f'{table}: a row holds columns outside the shape')
            w.writerow({c: '' if r[c] is None else re.sub(r'[\t\r\n]+', ' ', str(r[c])) for c in cols})


def read_table(path):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f, delimiter='\t'))


# ---------------------------------------------------------------- the limits report -------------------------------

def limits(observed, mappings):
    """One entry per table: names, types and fixed sentences only (no value, count or name from the tenant)."""
    out = []
    for table in ROLES:
        o, m = observed[table], mappings.get(table)
        rd = o['reader']
        listed = []
        for role, (kind, needed) in (roles(m) if m else ROLES[table]).items():
            spec = (m or {'fields': {}})['fields'].get(role, {})
            f = spec.get('field')
            if spec.get('join'):
                lk = load_lookups()[spec['join']]
                f = f"{lk['data_source']}.{lk['value']} (joined)"
            got = sorted(rd.seen[role]) if rd else []
            state = ('not named in the mapping' if not f else 'not in the extract' if not got else
                     'read' if rd.filled[role] else 'arrived, but no value could be read')
            listed.append({'role': role, 'needed': needed, 'person': kind == 'persons', 'wql_field': f,
                          'stands_for': spec.get('stands_for'), 'source_types': got, 'state': state,
                          'note': spec.get('note')})
        out.append({'table': table, 'data_source': m['data_source'] if m else None, 'state': o['state'],
                    'reason': o['reason'], 'roles': listed,
                    'limits': VARIANT_LIMITS[table, m['shape']] if m and m.get('shape') else LIMITS[table],
                    'not_loaded_fields': sorted(rd.unread) if rd else []})
    out += [{'table': t, 'data_source': None, 'state': 'not shaped', 'reason': why, 'roles': [], 'limits': [],
             'not_loaded_fields': []} for t, why in GAPS.items()]
    return out


def limits_markdown(entries):
    lines = ['# Event extract: what was shaped and its limits', '',
             'This file holds table, input and field names, types and fixed sentences only: no value, count or name '
             'from the tenant.', '']
    for e in entries:
        lines += [f"## `{e['table']}`: {e['state']}" + (f" ({e['reason']})" if e['reason'] else ''), '']
        if e['data_source']:
            lines += [f"Read from `{e['data_source']}`.", '']
        if e['roles']:
            lines += ['| Input | WQL field | Plan field | Arrived as | State |', '|---|---|---|---|---|']
            for r in e['roles']:
                tag = ' (needed)' if r['needed'] else ''
                tag += ' (person: compared or keyed, never written)' if r['person'] else ''
                lines.append(f"| {r['role']}{tag} | {_code(r['wql_field'])} | {_code(r['stands_for'])} | "
                             f"{', '.join(r['source_types']) or '-'} | {r['state']} |")
            lines.append('')
        lines += [f'- {x}' for x in e['limits']] + ([''] if e['limits'] else [])
        if e['not_loaded_fields']:
            lines += ['In the extract but not loaded: ' + ', '.join(f'`{f}`' for f in e['not_loaded_fields']) + '.', '']
    return '\n'.join(lines)


def detail(observed, tables):
    """Row, drop and kept-with-a-note counts: tenant numbers, for the private store only."""
    out = {t: {'state': o['state'], 'rows': len(tables.get(t, [])), 'dropped': o['reader'].dropped if o['reader'] else {},
               'kept': o['reader'].kept if o['reader'] else {}}
           for t, o in observed.items()}
    for t, o in observed.items():
        if o['reader'] and o['reader'].context:
            out[t]['context'] = o['reader'].context      # counted from the source, never a check's figure
    return out


def _code(v):
    return f'`{v}`' if v else '-'
