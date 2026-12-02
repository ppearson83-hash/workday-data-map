#!/usr/bin/env python3
"""ASM-025: shape connector extracts (WQL rows as JSONL) into the event tables the engine loads (engine.EXTRA).

One mapping file per table (mappings/<table>_wql.json) names the WQL data source and, for each input the shaper
understands (a role), the WQL field that holds it and the pull-plan field it stands for. The shaper reads only the
mapped fields of a row; everything else in the extract (amounts, comments, names) is never loaded, and a mapping that
names a table, a role or an output column outside the shape is refused.

    bp_step       one row per business process INSTANCE, not per step: the mapped source returns instances. An open
                  instance becomes its awaiting step; a finished one becomes one whole-process row. See LIMITS.
    period_close  one row per ledger period, closed when every status row of the period is closed.
    journal       one row per posted journal. Not shaped until a mapping names a posting date and a period field.
    time_block    no mapping yet (GAPS).

People: the only person reference that leaves this module is bp_step.approver, a key made with a private salt
(HMAC-SHA256, never the id). Every other person field is used to tell who a step waited on and then dropped, and
check_no_ids refuses tables in which any person id of the extract, or any worker id, survives.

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
SALT = 'approver_salt'
WHOLE = 'Whole process (instance level)'
AWAITING = 'Awaiting action (step not read)'
NO_PROCESS = '(process type not read)'

# role: (kind, needed). kind says how the value is taken; a person is only ever compared or keyed, never written.
ROLES = {
    'bp_step': {'id': ('text', True), 'initiated': ('date', True), 'status': ('label', True), 'completed': ('date', False),
                'process': ('label', False), 'awaiting_step': ('label', False), 'assigned': ('date', False),
                'rescinded_on': ('date', False), 'corrected': ('flag', False), 'sent_back': ('flag', False),
                'awaiting_persons': ('persons', False), 'subject': ('persons', False), 'managers': ('persons', False),
                'hr_partners': ('persons', False), 'finance_partners': ('persons', False)},
    'period_close': {'period': ('label', True), 'status': ('label', True), 'updated': ('date', True),
                     'period_end': ('date', True)},
    'journal': {'journal': ('id', True), 'source': ('label', True), 'posted': ('date', True), 'period': ('label', True),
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
        'Steps already completed inside an instance are not rows, step_order is blank, and BP-02 is therefore the '
        'share of instances (finished) and awaiting steps (open) over a week, not of every step.',
        'waiting_on comes from comparing the awaiting persons with the manager, HR partner and subject fields of the '
        'row, then from the step name; when neither is read it is "other".',
        'absent_no_delegate is 0 on every row: absence and delegation reads are not in the pull.',
        'A step awaiting several people gets one approver key for the group, so people are under-counted, never '
        'over-counted. An instance closed without an end date is not loaded.',
        'Whole-process rows name nobody, so the split by step shows only awaiting steps that enough people hold; the '
        'headline share is still computed over every row.',
    ],
    'period_close': [
        'A period is closed when every status row read for it is closed; its close date is the latest status update, '
        'so a period reopened and closed again shows the last close.',
        'One row per ledger period as the tenant names it (a period per company and ledger type where the tenant '
        'holds them apart).',
    ],
    'journal': [
        'Only posted journals are loaded, one row per journal; a journal whose period is not in period_close is '
        'not loaded.',
        'The accounting date is not a posting date: it always falls inside the period, so it would hide every late '
        'journal. The table is not shaped until the mapping names a field for the day the journal was posted.',
    ],
}


OUTCOMES = ('approved', 'sent_back', 'rescinded', 'corrected', 'cancelled', 'open')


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
    for key in ('where_field', 'order_field'):
        if m.get(key) is not None and not ALIAS.match(str(m[key])):
            raise ValueError(f'mapping {path.name}: {key} must be a WQL field alias')
    for name, allowed in (('outcomes', OUTCOMES), ('step_roles', engine.WAITING_ON)):
        for rule in m.get(name) or []:
            if not (isinstance(rule, list) and len(rule) == 2 and isinstance(rule[0], str) and rule[1] in allowed):
                raise ValueError(f'mapping {path.name}: each of {name} is [text, value] with a value the engine knows')
    for name in ('closed_statuses', 'posted_statuses', 'manual_sources'):
        if not all(isinstance(x, str) and x for x in m.get(name) or []):
            raise ValueError(f'mapping {path.name}: {name} is a list of texts')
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
    of the pull plan, plus the row key: the query reads nothing the staff notice does not list."""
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


def query(mapping, plan_fields=None, today=None):
    """The one WQL query for this mapping: named fields only, with the mapping's date window when it has one."""
    q = f"SELECT {', '.join(fields(mapping, plan_fields))} FROM {mapping['data_source']}"
    if mapping.get('where_field') and mapping.get('since_days'):
        since = (today or dt.date.today()) - dt.timedelta(days=int(mapping['since_days']))
        q += f" WHERE {mapping['where_field']} >= \"{since.isoformat()}\""
    return q


# ---------------------------------------------------------------- taking a value ----------------------------------

def _text(v):
    if isinstance(v, bool) or v is None or isinstance(v, (dict, list)):
        return None
    s = re.sub(r'[\t\r\n]+', ' ', str(v)).strip()
    return s or None


def _label(v):
    if isinstance(v, list):
        v = v[0] if v else None
    return _text(v.get('descriptor')) if isinstance(v, dict) else _text(v)


def _ids(v):
    """The ids of an instance, a list of instances or a plain id. Descriptors (names) are never taken."""
    items = v if isinstance(v, list) else [v]
    out = [(_text(i.get('id')) if isinstance(i, dict) else _text(i)) for i in items]
    return sorted({i for i in out if i})


def _date(v):
    m = DATE.match(_text(v) or '')
    return m.group(1) if m else None


def _flag(v):
    if isinstance(v, bool):
        return v
    return (_text(v) or '').lower() in ('1', 'true', 'yes', 'y')


TAKE = {'text': _text, 'label': _label, 'date': _date, 'flag': _flag, 'persons': _ids,
        'id': lambda v: (_ids(v) or [None])[0]}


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


class _Reader:
    """Takes mapped roles from raw rows and remembers, per role, whether the field came back and as what type."""

    def __init__(self, mapping):
        self.mapping, self.table = mapping, mapping['table']
        self.seen = {r: set() for r in ROLES[self.table]}
        self.mapped = {s['field'] for s in mapping['fields'].values() if s.get('field')}
        self.unread, self.person_ids, self.dropped = set(), set(), {}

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
            if kind == 'persons':
                self.person_ids |= set(out[role])
        return out

    def drop(self, why):
        self.dropped[why] = self.dropped.get(why, 0) + 1

    def missing(self):
        """Needed roles the extract never filled: the table cannot be shaped honestly without them."""
        return sorted(r for r, (_, needed) in ROLES[self.table].items() if needed and not self.seen[r])


# ---------------------------------------------------------------- the salt and the keys ---------------------------

def load_salt(folder):
    """The private salt for approver and instance keys: 64 hex characters in <folder>/approver_salt, written whole
    or not at all with mode 0600 (the differencing guard's pattern), and refused if anyone else can read it."""
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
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
    """A pseudonymous key: HMAC-SHA256 under the private salt, cut to 20 hex characters. Never the id itself."""
    if not re.fullmatch(r'[0-9a-f]{64}', salt or ''):
        raise Refused('a key needs the private salt (64 hex characters)')
    return f'{prefix}-' + hmac.new(bytes.fromhex(salt), str(value).encode(), hashlib.sha256).hexdigest()[:20]


# ---------------------------------------------------------------- the shapers ------------------------------------

def _rule(rules, text, default):
    """The value of the first [text, value] rule whose text is in the label, whatever its case."""
    low = (text or '').lower()
    for needle, value in rules or []:
        if needle.lower() in low:
            return value
    return default


def _any(needles, text):
    low = (text or '').lower()
    return any(n.lower() in low for n in needles or [])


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
        outcome = _rule(mapping.get('outcomes'), v['status'], 'approved' if v['completed'] else 'open')
        if v['rescinded_on']:
            outcome = 'rescinded'
        elif v['corrected'] and outcome == 'approved':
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
                       waiting_on=by_person or _rule(mapping.get('step_roles'), v['awaiting_step'], 'other'),
                       approver=key(salt, '|'.join(sorted(who))) if who else None)
        else:
            end = v['completed'] or v['rescinded_on']
            if not end:
                rd.drop('closed_without_end_date')
                continue
            row.update(step=WHOLE, started=v['initiated'], completed=end, waiting_on='other', approver=None)
        rows.append({c: row[c] for c in engine.EXTRA['bp_step']})
    return rows, rd


def shape_period_close(raw_rows, mapping, salt=None):
    rd = _Reader(mapping)
    periods = {}
    for raw in raw_rows:
        v = rd.take(raw)
        if v['period'] is None:
            rd.drop('no_period')
            continue
        p = periods.setdefault(v['period'], {'end': None, 'closed': [], 'open': False})
        p['end'] = p['end'] or v['period_end']
        is_closed = _any(mapping.get('closed_statuses'), v['status']) and v['updated']
        p['closed'].append(v['updated']) if is_closed else p.update(open=True)
    rows = []
    for name in sorted(periods):
        p = periods[name]
        if not p['end']:
            rd.drop('no_period_end')
            continue
        rows.append({'period': name, 'period_end': p['end'], 'closed': '' if p['open'] else max(p['closed'])})
    return rows, rd


def shape_journal(raw_rows, mapping, salt):
    rd = _Reader(mapping)
    rows, seen = [], set()
    for raw in raw_rows:
        v = rd.take(raw)
        if v['journal'] is None or v['posted'] is None or v['period'] is None:
            rd.drop('no_id_posting_date_or_period')
            continue
        if v['status'] is not None and not _any(mapping.get('posted_statuses'), v['status']):
            rd.drop('not_posted')
            continue
        if v['journal'] in seen:        # journal lines repeat their journal: one row per journal
            continue
        seen.add(v['journal'])
        rows.append({'journal': key(salt, v['journal'], 'j'), 'period': v['period'], 'posted': v['posted'],
                     'source': 'manual' if _any(mapping.get('manual_sources'), v['source']) else 'system'})
    return rows, rd


SHAPERS = {'bp_step': shape_bp_step, 'period_close': shape_period_close, 'journal': shape_journal}


def shape(extracts, mappings, salt, worker_ids=()):
    """extracts: {table: raw rows}. Returns (tables, observed). tables holds only the tables that could be shaped;
    observed[table] = {'state', 'reason', 'reader'} for the limits report and the private detail file."""
    tables, observed = {}, {}
    for table in ROLES:
        m = mappings.get(table)
        if m is None or table not in extracts:
            observed[table] = {'state': 'not read', 'reason': 'no extract for this table in the store', 'reader': None}
            continue
        unnamed = sorted(r for r, (_, needed) in ROLES[table].items() if needed and not m['fields'][r].get('field'))
        if unnamed:
            observed[table] = {'state': 'not shaped', 'reader': None,
                               'reason': f"the mapping names no field for: {', '.join(unnamed)}"}
            continue
        rows, rd = SHAPERS[table](extracts[table], m, salt)
        if rd.missing():
            observed[table] = {'state': 'not shaped', 'reader': rd,
                               'reason': f"the extract holds nothing for: {', '.join(rd.missing())}"}
            continue
        tables[table] = rows
        observed[table] = {'state': 'shaped', 'reason': None, 'reader': rd}
    if 'journal' in tables:
        known = {r['period'] for r in tables.get('period_close', [])}
        if 'period_close' not in tables:
            del tables['journal']
            observed['journal'].update(state='not shaped', reason='period_close was not shaped, and every journal '
                                                                 'needs its period there')
        else:
            kept = [r for r in tables['journal'] if r['period'] in known]
            observed['journal']['reader'].dropped['period_not_in_period_close'] = len(tables['journal']) - len(kept)
            tables['journal'] = kept
    ids = set(worker_ids)
    for o in observed.values():
        if o['reader']:
            ids |= o['reader'].person_ids
    check_no_ids(tables, ids)
    return tables, observed


def check_no_ids(tables, ids):
    """Refuse tables in which a person id of the extract or a worker id survives in any cell."""
    ids = {str(i) for i in ids if i not in (None, '')}
    for table, rows in tables.items():
        cols = engine.EXTRA[table]
        for r in rows:
            if set(r) != set(cols):
                raise Refused(f'{table}: a row holds columns outside the shape')
            if ids & {str(x) for x in r.values() if x not in (None, '')}:
                raise Refused(f'{table}: a person id survived shaping; nothing was written')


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
            state = 'not named in the mapping' if not f else 'read' if got else 'not in the extract'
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
    """Row and drop counts: tenant numbers, for the private store only."""
    return {t: {'state': o['state'], 'rows': len(tables.get(t, [])), 'dropped': o['reader'].dropped if o['reader'] else {}}
            for t, o in observed.items()}


def _code(v):
    return f'`{v}`' if v else '-'
