#!/usr/bin/env python3
"""ASM-025: shape connector extracts (WQL rows as JSONL) into the event tables the engine loads (engine.EXTRA).

One mapping file per table (mappings/<table>_wql.json) names the WQL data source and, for each input the shaper
understands (a role), the WQL field that holds it and the pull-plan field it stands for. The shaper reads only the
mapped fields of a row; everything else in the extract (amounts, comments, names) is never loaded, and a mapping that
names a table, a role or an output column outside the shape is refused.

    bp_step       one row per business process INSTANCE, not per step: the mapped source returns instances. An open
                  instance becomes its awaiting step; a finished one becomes one whole-process row. See LIMITS.
    period_close  one row per ledger period, open or closed as its latest status row says.
    journal       one row per posted journal. Not shaped until a mapping names a posting date and a period field.
    time_block    no mapping yet (GAPS).

People: the only person reference that leaves this module is bp_step.approver, a key made with a private salt
(HMAC-SHA256, never the id). Every other person field is used to tell who a step waited on and then dropped, and
check_no_ids refuses tables in which a person id or name of the extract, or a worker id, survives in any cell.

qualify() marks what the shaped rows cannot support in the pack's results: on instance-level rows BP-02 is not
assessable, because an end-to-end duration is not a wait on a step.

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
OUTCOMES = ('approved', 'sent_back', 'rescinded', 'corrected', 'cancelled', 'open')
BP02, BP06 = 'ASM-EV-BP-02', 'ASM-EV-BP-06'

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
GAPS = {'time_block': 'no mapping: the field list of a time block WQL source has not been read, and the map holds the '
                      'time block table as a stub. Its worker column is the worker id the engine joins on, so it '
                      'needs its own review before it is shaped'}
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
INSTANCE_ONLY = ('the business process rows are instance level: the awaiting step and its assignment date were not '
                 'read, so each row is an end-to-end duration and not a wait on a step')
MIXED_NOTE = ('finished instances count end to end (one row each); only instances still in progress are measured on '
              'their awaiting step')
WINDOW_NOTE = ('the read took only instances initiated inside its date window, so older instances are missing, '
               'including any still open')


class Refused(Exception):
    pass


# ---------------------------------------------------------------- mappings ---------------------------------------

def load_mapping(path):
    """A mapping, checked against the shape: a known table, known roles only, plain WQL names, known outputs."""
    path = Path(path)
    m = json.loads(path.read_text())
    table, bad = m.get('table'), []
    if table not in ROLES or table not in engine.EXTRA:
        raise ValueError(f'mapping {path.name}: table must be one of {sorted(ROLES)}')
    roles = m.get('fields') or {}
    bad += [r for r in roles if r not in ROLES[table]] + [r for r in ROLES[table] if r not in roles]
    for r, spec in roles.items():
        f = spec.get('field')
        if f is not None and not ALIAS.match(str(f)):
            bad.append(r)
    if bad or not SOURCE.match(str(m.get('data_source', ''))):
        raise ValueError(f'mapping {path.name}: every role of {table} needs an entry with a WQL field alias (or field '
                         f'null), no other role may be named, and data_source must be a WQL source: {sorted(set(bad))}')
    if m.get('where_field') is not None and not ALIAS.match(str(m['where_field'])):
        raise ValueError(f'mapping {path.name}: where_field must be a WQL field alias')
    for name, allowed in (('outcomes', OUTCOMES), ('step_roles', engine.WAITING_ON)):
        for rule in m.get(name) or []:
            if not (isinstance(rule, list) and len(rule) == 2 and isinstance(rule[0], str) and rule[1] in allowed):
                raise ValueError(f'mapping {path.name}: each of {name} is [text, value] with a value the engine knows')
    for name in ('closed_statuses', 'posted_statuses', 'manual_sources'):
        if not all(isinstance(x, str) and x for x in m.get(name) or []):
            raise ValueError(f'mapping {path.name}: {name} is a list of texts')
    if not isinstance(m.get('scope', ''), str) or not re.fullmatch(r"[A-Za-z0-9 ,.:;'()/-]{0,300}", m.get('scope', '')):
        raise ValueError(f'mapping {path.name}: scope is one plain sentence')
    return m


def load_mappings(folder=MAPPINGS):
    out = {}
    for p in sorted(Path(folder).glob('*.json')):
        m = load_mapping(p)
        if m['table'] in out:
            raise ValueError(f"two mappings for {m['table']}")
        out[m['table']] = m
    return out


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
    return sorted(r for r, (_, needed) in ROLES[mapping['table']].items()
                  if needed and mapping['fields'][r].get('field') not in got)


def _since(mapping, today=None):
    if mapping.get('where_field') and mapping.get('since_days'):
        return ((today or dt.date.today()) - dt.timedelta(days=int(mapping['since_days']))).isoformat()
    return None


def query(mapping, plan_fields=None, today=None):
    """The one WQL query for this mapping: named fields only, with the mapping's date window when it has one."""
    q = f"SELECT {', '.join(fields(mapping, plan_fields))} FROM {mapping['data_source']}"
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
    since = _since(mapping, today)
    if since:
        out.append(f"Filtered on {mapping['where_field']} (not selected): rows on or after {since} only.")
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


TAKE = {'text': _text, 'label': _label, 'type_label': _type_label, 'instance': _instance, 'date': _date,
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
        self.mapping, self.table = mapping, mapping['table']
        self.seen = {r: set() for r in ROLES[self.table]}
        self.filled = {r: False for r in ROLES[self.table]}
        self.mapped = {s['field'] for s in mapping['fields'].values() if s.get('field')}
        self.unread, self.person_ids, self.person_names = set(), set(), set()
        self.dropped, self.kept, self.names = {}, {}, {}

    def take(self, raw):
        self.unread |= set(raw) - self.mapped
        out = {}
        for role, (kind, _) in ROLES[self.table].items():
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
        needed = [r for r, (_, n) in ROLES[self.table].items() if n]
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
                       approver=key(salt, '|'.join(sorted(who))) if who else None)
        else:
            end = v['completed'] or v['rescinded_on']
            if not end:
                rd.keep('ended_with_no_end_date_as_zero_length')
                end = v['initiated']
            row.update(step=WHOLE, started=v['initiated'], completed=max(end, v['initiated']), waiting_on='other',
                       approver=None)
        rows.append({c: row[c] for c in engine.EXTRA['bp_step']})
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


def shape(extracts, mappings, salt, worker_ids=()):
    """extracts: {table: raw rows}. Returns (tables, observed). tables holds only the tables that could be shaped;
    observed[table] = {'state', 'reason', 'reader', 'instance_only'} for the limits report, qualify() and the
    private detail file."""
    tables, observed = {}, {}
    for table in ROLES:                    # period_close before journal: a journal's period is looked up there
        m = mappings.get(table)
        o = observed[table] = {'state': 'not read', 'reason': 'no extract for this table in the store', 'reader': None}
        if m is None or table not in extracts:
            continue
        unnamed = sorted(r for r, (_, needed) in ROLES[table].items() if needed and not m['fields'][r].get('field'))
        if unnamed:
            o.update(state='not shaped', reason=f"the mapping names no field for: {', '.join(unnamed)}")
            continue
        if table == 'journal':
            if 'period_close' not in tables:
                o.update(state='not shaped', reason='period_close was not shaped, and every journal needs its period there')
                continue
            rows, rd = shape_journal(extracts[table], m, salt, observed['period_close']['reader'].names)
        else:
            rows, rd = {'bp_step': shape_bp_step, 'period_close': shape_period_close}[table](extracts[table], m, salt)
        o['reader'] = rd
        why = rd.problem() or (None if rows else 'no row of the extract could be shaped')
        if why:
            o.update(state='not shaped', reason=why)
            continue
        tables[table] = rows
        o.update(state='shaped', reason=None)
        if table == 'bp_step':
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

def qualify(res, observed, windowed=()):
    """Mark in the pack's results what the shaped rows cannot support. On instance-level rows BP-02 is not
    assessable: its thresholds are for a wait on a step, and an end-to-end duration against them would be a false
    red, amber or green. BP-06 counts instances and stands. windowed: tables whose read had a date window."""
    o = observed.get('bp_step') or {}
    if o.get('state') != 'shaped':
        return res
    window = [WINDOW_NOTE] if 'bp_step' in windowed else []
    for r in res['results']:
        if r['id'] == BP02 and o.get('instance_only'):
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
        roles = []
        for role, (kind, needed) in ROLES[table].items():
            spec = (m or {'fields': {}})['fields'].get(role, {})
            f = spec.get('field')
            got = sorted(rd.seen[role]) if rd else []
            state = ('not named in the mapping' if not f else 'not in the extract' if not got else
                     'read' if rd.filled[role] else 'arrived, but no value could be read')
            roles.append({'role': role, 'needed': needed, 'person': kind == 'persons', 'wql_field': f,
                          'stands_for': spec.get('stands_for'), 'source_types': got, 'state': state,
                          'note': spec.get('note')})
        out.append({'table': table, 'data_source': m['data_source'] if m else None, 'state': o['state'],
                    'reason': o['reason'], 'roles': roles, 'limits': LIMITS[table],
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
    return {t: {'state': o['state'], 'rows': len(tables.get(t, [])), 'dropped': o['reader'].dropped if o['reader'] else {},
                'kept': o['reader'].kept if o['reader'] else {}}
            for t, o in observed.items()}


def _code(v):
    return f'`{v}`' if v else '-'
