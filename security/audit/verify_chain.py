#!/usr/bin/env python3
"""SEC-007: verify the audit chain over event_log and sod_audit, and name the first broken link.

    python3 security/audit/verify_chain.py --db <dbname or postgres URL>            # live database
    python3 security/audit/verify_chain.py --export <dir>                           # an export (export_log.py)
    ... --anchor <hex>                    also require a published head hash to be in the chain (repeatable)

Each link is row_hash = sha256(prev_hash || canonical text of the row); the first prev_hash is 32 zero bytes
(blueprint/core/migrations/0046_tamper_evident_log.sql). Against the live database it also rebuilds each row's
canonical text from the row's raw columns, with pg_catalog built-ins only and never the core's own
core_audit_text_* functions (which the owner could replace), so an edited row, an edited link, a missing link, a
deleted row or a gap in seq all fail. It also checks the logs and the chain are plain tables with no rewrite rules,
and that every hashed column still has its own built-in type (a type or domain the owner made could bring its own
cast to json, which would beat a search_path pin). Against an export it checks the manifest's segment
hashes and the links inside them (an export carries the canonical text, so no database is needed).

An anchor is a head hash published outside the database (the audit-anchor workflow's summary). If the owner rewrote
rows and links together, the chain is consistent with itself but the anchored hash is no longer in it.

Connect as a login granted core_auditor (it reads everything this needs and can write nothing). The script uses
psql, so PGHOST/PGUSER/PGPASSWORD work as usual. Exit 0 when intact, 1 when broken, 2 on a usage or connection
error. Prints counts and hashes only, never row contents.
"""
import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys

GENESIS = '00' * 32
FORMAT = 'audit-chain/1'

# The row text, built here from the raw columns with pg_catalog built-ins only. It is the same expression as
# core_audit_text_event / core_audit_text_sod in 0046, but the verifier never calls those functions: the owner can
# replace a function in the core schema (and make it return a row's old text), not a pg_catalog built-in. A link the
# trigger wrote with a replaced function fails here too, because this text is what the hash must cover.
TS = """case when pg_catalog.isfinite({c}) then pg_catalog.to_char({c} at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z" BC')
                else {c}::text end"""
EVENT_TEXT = """pg_catalog.jsonb_build_object(
    'log', 'event_log', 'id', e.id, 'event_type', e.event_type, 'subject_type', e.subject_type,
    'subject_id', e.subject_id,
    'effective_date', case when pg_catalog.isfinite(e.effective_date) then pg_catalog.to_char(e.effective_date, 'YYYY-MM-DD BC')
                           else e.effective_date::text end,
    'recorded_at', """ + TS.format(c='e.recorded_at') + """,
    'payload', e.payload, 'previous', e.previous, 'reason_code', e.reason_code,
    'actor_person_id', e.actor_person_id, 'actor_service', e.actor_service, 'via_agent', e.via_agent,
    'rationale', e.rationale, 'bp_instance_id', e.bp_instance_id, 'parent_event_id', e.parent_event_id,
    'corrects_event_id', e.corrects_event_id, 'rescinds_event_id', e.rescinds_event_id,
    'load_batch_id', e.load_batch_id, 'idempotency_key', e.idempotency_key, 'rule_id', e.rule_id,
    'rule_version', e.rule_version, 'agent_run_id', e.agent_run_id, 'txid', e.txid::text)::text"""
SOD_TEXT = """pg_catalog.jsonb_build_object(
    'log', 'sod_audit', 'id', s.id, 'table_name', s.table_name, 'op', s.op, 'old_row', s.old_row,
    'new_row', s.new_row, 'actor_person_id', s.actor_person_id, 'via_agent', s.via_agent, 'db_user', s.db_user,
    'at', """ + TS.format(c='s.at') + """)::text"""
# Version 2 (core 0067, SEC-011): the personal columns are replaced by the link's salted digest, so the text holds no
# personal value and survives erasure. Same built-ins as version 1.
EVENT_TEXT_V2 = """pg_catalog.jsonb_build_object(
    'log', 'event_log', 'text_version', 2, 'id', e.id, 'event_type', e.event_type, 'subject_type', e.subject_type,
    'subject_id', e.subject_id,
    'effective_date', case when pg_catalog.isfinite(e.effective_date) then pg_catalog.to_char(e.effective_date, 'YYYY-MM-DD BC')
                           else e.effective_date::text end,
    'recorded_at', """ + TS.format(c='e.recorded_at') + """,
    'personal', pg_catalog.encode(c.personal_digest, 'hex'), 'reason_code', e.reason_code,
    'actor_person_id', e.actor_person_id, 'actor_service', e.actor_service, 'via_agent', e.via_agent,
    'bp_instance_id', e.bp_instance_id, 'parent_event_id', e.parent_event_id,
    'corrects_event_id', e.corrects_event_id, 'rescinds_event_id', e.rescinds_event_id,
    'load_batch_id', e.load_batch_id, 'idempotency_key', e.idempotency_key, 'rule_id', e.rule_id,
    'rule_version', e.rule_version, 'agent_run_id', e.agent_run_id, 'txid', e.txid::text,
    'erasure', case when e.event_type in ('person.erased', 'candidate.erased') then e.payload end)::text"""
SOD_TEXT_V2 = """pg_catalog.jsonb_build_object(
    'log', 'sod_audit', 'text_version', 2, 'id', s.id, 'table_name', s.table_name, 'op', s.op,
    'personal', pg_catalog.encode(c.personal_digest, 'hex'), 'actor_person_id', s.actor_person_id,
    'via_agent', s.via_agent, 'db_user', s.db_user,
    'at', """ + TS.format(c='s.at') + """)::text"""
# The binding of a version 2 link's digest to the row's values: with the salt, the digest must be
# sha256(salt || personal text); without it, the row must be erased (values replaced, a tombstone naming it).
# Needs core_audit_verifier (the salt); the export never reads the salt and does not run this.
EVENT_PERSONAL = ("pg_catalog.jsonb_build_object('payload', case when e.event_type in ('person.erased', 'candidate.erased') "
                  "then null else e.payload end, 'previous', e.previous, 'rationale', e.rationale)::text")
SOD_PERSONAL = "pg_catalog.jsonb_build_object('old_row', s.old_row, 'new_row', s.new_row)::text"
BINDING = """case when c.text_version = 2 then
      case when sa.salt is not null then
             case when pg_catalog.sha256(sa.salt || pg_catalog.convert_to(case c.log when 'event_log' then """ + EVENT_PERSONAL + """
                                                                       else """ + SOD_PERSONAL + """ end, 'UTF8'))
                       = c.personal_digest then 'ok' else 'mismatch' end
           when t.row_id is not null and (c.log = 'event_log' and e.payload = '{"erased": true}'::jsonb and e.previous is null
                                          and e.rationale is null
                                          or c.log = 'sod_audit' and s.old_row is null and s.new_row is null) then 'erased'
           else 'no_salt' end end"""

# Name resolution pinned to pg_catalog: no function, operator or cast from the core schema (or pg_temp) is used.
PIN = "set search_path = pg_catalog;\n"

# The three relations must be plain tables in the schema, with no rewrite rules and no child tables, so what is read
# is the stored rows. The walk also reads them with ONLY, so a child table's copy of a row can never stand in for it.
SHAPE_SQL = PIN + """
select json_build_object('problems', (
  select string_agg(n || ' is not a plain table', '; ' order by n) from unnest(array['event_log', 'sod_audit', 'audit_chain']) n
   where not exists (select 1 from pg_class c where c.relnamespace = {schema}::regnamespace and c.relname = n
                       and c.relkind = 'r' and not c.relhassubclass   -- no child table to hide rows in
                       and not exists (select 1 from pg_rewrite w where w.ev_class = c.oid))),
  'columns', (
  select json_agg(json_build_object('table', c.relname, 'column', a.attname, 'type', format_type(a.atttypid, null),
                                    'builtin', t.oid < 16384 and t.typtype = 'b' and t.typnamespace = 'pg_catalog'::regnamespace)
                  order by c.relname, a.attnum)
    from pg_class c join pg_attribute a on a.attrelid = c.oid join pg_type t on t.oid = a.atttypid
   where c.relnamespace = {schema}::regnamespace and c.relname in ('event_log', 'sod_audit', 'audit_chain')
     and a.attnum > 0 and not a.attisdropped))
"""

# Every column the hash or the walk reads, with its exact built-in type. The text is built by casts and the json
# conversion of each column's type, which resolve by type, not by search_path: a column changed to a type or domain
# the owner made (with its own cast to json) could map a forged value back to the old text. A built-in base type
# has only built-in casts, and nobody but a superuser can add one. Other columns may be added later; they are not
# hashed, so they are not checked.
HASHED = {
    'event_log': {'id': 'bigint', 'event_type': 'text', 'subject_type': 'text', 'subject_id': 'uuid',
                  'effective_date': 'date', 'recorded_at': 'timestamp with time zone', 'payload': 'jsonb',
                  'previous': 'jsonb', 'reason_code': 'text', 'actor_person_id': 'uuid', 'actor_service': 'text',
                  'via_agent': 'text', 'rationale': 'text', 'bp_instance_id': 'uuid', 'parent_event_id': 'bigint',
                  'corrects_event_id': 'bigint', 'rescinds_event_id': 'bigint', 'load_batch_id': 'bigint',
                  'idempotency_key': 'text', 'rule_id': 'text', 'rule_version': 'integer', 'agent_run_id': 'uuid',
                  'txid': 'xid8'},
    'sod_audit': {'id': 'bigint', 'table_name': 'text', 'op': 'text', 'old_row': 'jsonb', 'new_row': 'jsonb',
                  'actor_person_id': 'uuid', 'via_agent': 'text', 'db_user': 'text', 'at': 'timestamp with time zone'},
    'audit_chain': {'seq': 'bigint', 'log': 'text', 'row_id': 'bigint', 'text_version': 'smallint',
                    'prev_hash': 'bytea', 'row_hash': 'bytea', 'personal_digest': 'bytea'},
}


def shape_problems(columns):
    """What is wrong with the hashed columns: a missing or renamed column, another type, or a type that is not a
    built-in base type (an enum, a domain, a composite or anything the owner created)."""
    seen = {(c['table'], c['column']): c for c in columns or []}
    problems = []
    for table, cols in HASHED.items():
        for name, want in cols.items():
            c = seen.get((table, name))
            if c is None:
                problems.append(f'{table}.{name} is missing')
            elif c['type'] != want or not c['builtin']:
                problems.append(f"{table}.{name} is {c['type']}{'' if c['builtin'] else ' (not a built-in base type)'}, "
                                f'not {want}')
    return problems


LINKS_SQL = PIN + """
select json_build_object(
  'seq', c.seq, 'log', c.log, 'row_id', c.row_id, 'text_version', c.text_version,
  'prev_hash', encode(c.prev_hash, 'hex'), 'row_hash', encode(c.row_hash, 'hex'),
  'text', case when c.log = 'event_log' and e.id is not null and c.text_version = 2 then """ + EVENT_TEXT_V2 + """
                when c.log = 'sod_audit' and s.id is not null and c.text_version = 2 then """ + SOD_TEXT_V2 + """
                when t.row_id is not null then null
                when c.log = 'event_log' and e.id is not null then """ + EVENT_TEXT + """
                when c.log = 'sod_audit' and s.id is not null then """ + SOD_TEXT + """ end,
  'erased', t.row_id is not null and (e.id is not null or s.id is not null),
  'erasure_event', r.event_id, 'erasure_subject', r.subject_id{binding})
from only {s}.audit_chain c
left join only {s}.event_log e on c.log = 'event_log' and e.id = c.row_id
left join only {s}.sod_audit s on c.log = 'sod_audit' and s.id = c.row_id
left join only {s}.audit_erasure t on t.log = c.log and t.row_id = c.row_id
left join only {s}.erasure_register r on r.id = t.erasure_id{salt_join}
where c.seq > {after}
order by c.seq
"""
# The erasure register (ids, dates, counts; never a name), checked against the chained erasure events and copied into
# every export, so an erasure stays on record outside the database (a restore re-applies it, SEC-014).
REGISTER_SQL = PIN + """
select json_build_object('register', json_build_object('id', r.id, 'kind', r.kind, 'subject_id', r.subject_id,
  'erased_at', r.erased_at, 'erased_by', r.erased_by, 'event_id', r.event_id, 'counts', r.counts))
from only {s}.erasure_register r order by r.id
"""
# Live only: each erasure's officer held privacy_officer that day and its scope names no one else (core 0067).
ERASURE_PROBLEMS_SQL = PIN + """
select json_build_object('erasure_problem', json_build_object('erasure_id', x.erasure_id, 'problem', x.problem))
from {s}.core_erasure_problems() x order by x.erasure_id
"""
UNCHAINED_SQL = PIN + """
select json_build_object('log', x.log, 'row_id', x.id) from (
  select 'event_log' as log, e.id from only {s}.event_log e
   where not exists (select 1 from only {s}.audit_chain c where c.log = 'event_log' and c.row_id = e.id)
  union all
  select 'sod_audit', s.id from only {s}.sod_audit s
   where not exists (select 1 from only {s}.audit_chain c where c.log = 'sod_audit' and c.row_id = s.id)
) x order by x.log, x.id limit 1
"""


def ident(name):
    if not name or '\x00' in name:
        raise ValueError('a schema name is required')
    return '"' + name.replace('"', '""') + '"'


def literal(v):
    return "'" + str(v).replace("'", "''") + "'"


def links_sql(after=0, schema='public', binding=False):
    """The links after a seq with the text each hash covers. binding=True (the verifier, which holds
    core_audit_verifier) also checks each version 2 digest against the row's values and salt; the export does not
    read the salt."""
    s = ident(schema)
    return LINKS_SQL.format(
        s=s, after=int(after),
        binding=(", 'binding', " + BINDING) if binding else '',
        salt_join=(f"\nleft join only {s}.audit_salt sa on sa.log = c.log and sa.row_id = c.row_id" if binding else ''))


def check_shape(db, schema='public'):
    for line in psql_lines(db, SHAPE_SQL.format(schema=literal(ident(schema)))):
        shape = json.loads(line)
        problems = ([shape['problems']] if shape.get('problems') else []) + shape_problems(shape.get('columns'))
        if problems:
            raise Broken(None, '; '.join(problems))


class Broken(Exception):
    def __init__(self, link, why):
        self.link, self.why = link, why
        where = f"seq {link['seq']} ({link['log']} row {link['row_id']})" if link and 'seq' in link else \
            (f"{link['log']} row {link['row_id']}" if link else 'the chain')
        super().__init__(f'first broken link: {where}: {why}')


def psql_lines(db, sql):
    """Run a script through psql in one session and yield its rows (one JSON value per line)."""
    cmd = ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-f', '-']
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding='utf-8')
    p.stdin.write(sql)
    p.stdin.close()
    done = False
    try:
        for line in p.stdout:
            line = line.rstrip('\n')
            if line:
                yield line
        done = True
    finally:
        if not done:
            p.kill()
            p.wait()
    err = p.stderr.read()
    if p.wait() != 0:
        raise ConnectionError(err.strip() or f'psql exited {p.returncode}')


def link_hash(prev_hex, canon):
    return hashlib.sha256(bytes.fromhex(prev_hex) + canon.encode('utf-8')).hexdigest()


ERASURE_TYPES = ('person.erased', 'candidate.erased')


class Walker:
    """Checks links in seq order; remembers the head and every hash seen (for anchors). finish() then checks every
    erased row against the chained erasure events and the erasure register."""

    def __init__(self, start_seq=0, start_prev=GENESIS, keep_hashes=False):
        self.start = start_seq
        self.seq, self.head, self.count = start_seq, start_prev, 0
        self.hashes = set() if keep_hashes else None
        self.v2 = False
        self.erased = []          # erased links: (link, the register's event id and subject)
        self.erasures = {}        # event_log id of a chained erasure event -> seq, subject, the rows it lists

    def add(self, link):
        if link['seq'] != self.seq + 1:
            raise Broken(link, f"seq jumps from {self.seq} to {link['seq']} (a link is missing)")
        if link['prev_hash'] != self.head:
            raise Broken(link, 'prev_hash is not the previous link\'s hash')
        version = link.get('text_version', 1)
        if version == 2:
            self.v2 = True
        elif self.v2:
            raise Broken(link, 'a version 1 link after a version 2 link (the version boundary was reset)')
        if version == 1 and link.get('erased'):
            # A version 1 row hashes its values in clear, so once they are gone nothing proves the rest of it: core
            # 0067 never erases one (the v1_history hold), so a tombstone on one is a forgery.
            raise Broken(link, 'a version 1 row carries a tombstone: version 1 rows are never erased (a forged erasure)')
        if link.get('text') is None:
            raise Broken(link, 'the row it links is missing')
        elif link_hash(link['prev_hash'], link['text']) != link['row_hash']:
            raise Broken(link, 'the row does not match its hash (the row or the link was changed)')
        binding = link.get('binding')
        if binding == 'mismatch':
            raise Broken(link, "the row's values do not match its personal digest (a value was changed)")
        if binding == 'no_salt':
            raise Broken(link, 'the salt is missing but the row was not erased (no tombstone, or values still there)')
        if version == 2 and link['log'] == 'event_log':
            t = json.loads(link['text'])
            if t.get('event_type') in ERASURE_TYPES:
                er = (t.get('erasure') or {}).get('erased') or {}
                # Only core_erase writes one: a signed-in person (the officer) with reason erasure.
                if not t.get('actor_person_id') or t.get('reason_code') != 'erasure':
                    raise Broken(link, 'an erasure event that core_erase did not write (no officer, or not reason erasure)')
                self.erasures[t['id']] = {'seq': link['seq'], 'subject': t.get('subject_id'),
                                          'actor': t.get('actor_person_id'),
                                          'scope': {str(x) for x in (er.get('subjects') or [])},
                                          'rows': {(log, int(i)) for log in ('event_log', 'sod_audit')
                                                   for i in (er.get(log) or [])}}
        if link.get('erased'):
            self.erased.append(link)
        self.seq, self.head, self.count = link['seq'], link['row_hash'], self.count + 1
        if self.hashes is not None:
            self.hashes.add(link['row_hash'])

    def finish(self, register=None):
        """A tombstone counts only when the erasure it names was written by core_erase: its register row's event is a
        chained person.erased or candidate.erased event, later in the chain, about the same subject, that lists this
        exact row. A tombstone the owner inserted by hand fails here. register (the erasure_register rows) is checked
        both ways when the walk starts at seq 1."""
        for link in self.erased:
            ev = self.erasures.get(link.get('erasure_event'))
            key = (link['log'], link['row_id'])
            if ev is None:
                raise Broken(link, 'the row was erased, but its erasure names no chained erasure event (a forged tombstone)')
            if ev['seq'] <= link['seq']:
                raise Broken(link, 'the row was erased by an erasure event that comes before it in the chain')
            if str(ev['subject']) != str(link.get('erasure_subject')):
                raise Broken(link, "the row's erasure is recorded for another subject than its erasure event's")
            if key not in ev['rows']:
                raise Broken(link, 'the row was erased, but its erasure event does not list it (a forged tombstone)')
            if link['log'] == 'event_log':
                t = json.loads(link['text'])
                if str(t.get('subject_id')) not in ev['scope'] and str(t.get('bp_instance_id')) not in ev['scope']:
                    raise Broken(link, "the row was erased, but it is not about anyone in its erasure's scope")
        if register is None:
            return
        seen = set()
        for r in register:
            ev = self.erasures.get(r['event_id'])
            if ev is None:
                if self.start == 0:
                    raise Broken(None, f"erasure {r['id']} names event {r['event_id']}, which is not a chained erasure event")
                continue                    # its event is in an earlier export
            if str(ev['subject']) != str(r['subject_id']):
                raise Broken(None, f"erasure {r['id']} is for another subject than its event {r['event_id']}")
            if r.get('erased_by') is not None and str(r['erased_by']) != str(ev['actor']):
                raise Broken(None, f"erasure {r['id']} names another officer than its event {r['event_id']}")
            seen.add(r['event_id'])
        missing = set(self.erasures) - seen
        if missing:
            raise Broken(None, f'erasure event(s) {sorted(missing)} have no row in erasure_register (the register was cut)')


def verify_db(db, anchors=(), schema='public'):
    """The shape check, the walk and the unlinked-row check run in one read-only snapshot, with the three tables
    locked against DDL, so nothing can change their shape between the check and the walk."""
    s = ident(schema)
    shape = SHAPE_SQL.format(schema=literal(s)) + ';\n'
    # The shape is checked before the lock (a view or a missing table would refuse it) and again once the lock is
    # held, so DDL between the first check and the lock is caught too.
    script = (PIN + 'begin isolation level repeatable read read only;\n' + shape
              + f'lock table only {s}.event_log, only {s}.sod_audit, only {s}.audit_chain in access share mode;\n'
              + shape + links_sql(0, schema, binding=True) + ';\n' + REGISTER_SQL.format(s=s) + ';\n'
              + ERASURE_PROBLEMS_SQL.format(s=s) + ';\n' + UNCHAINED_SQL.format(s=s) + ';\ncommit;\n')
    w = Walker(keep_hashes=bool(anchors))
    register = []
    lines = psql_lines(db, script)
    try:
        for _ in range(2):
            got = json.loads(next(lines))
            problems = ([got['problems']] if got.get('problems') else []) + shape_problems(got.get('columns'))
            if problems:
                raise Broken(None, '; '.join(problems))
        for line in lines:
            row = json.loads(line)
            if 'register' in row:
                register.append(row['register'])
            elif 'erasure_problem' in row:
                p = row['erasure_problem']
                raise Broken(None, f"erasure {p['erasure_id']}: {p['problem']}")
            elif 'seq' not in row:
                raise Broken(row, 'the row has no link in the chain')
            else:
                w.add(row)
    finally:
        lines.close()
    w.finish(register)
    check_anchors(w, anchors)
    return w


def read_manifest(export_dir):
    with open(os.path.join(export_dir, 'manifest.json'), encoding='utf-8') as f:
        m = json.load(f)
    if m.get('format') != FORMAT:
        raise ValueError(f"manifest format {m.get('format')!r} is not {FORMAT!r}")
    return m


def verify_export(export_dir, anchors=()):
    m = read_manifest(export_dir)
    w = Walker(start_seq=m['from_seq'] - 1, start_prev=m['start_prev_hash'], keep_hashes=bool(anchors))
    for seg in m['segments']:
        path = os.path.join(export_dir, seg['file'])
        with open(path, 'rb') as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        if digest != seg['sha256']:
            raise Broken(None, f"segment {seg['file']} does not match the manifest's sha256")
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            for line in f:
                if line.strip():
                    w.add(json.loads(line))
    if w.seq != m['through_seq'] or w.head != m['head_hash'] or w.count != m['rows']:
        raise Broken(None, f"the segments end at seq {w.seq} with head {w.head}, the manifest says seq {m['through_seq']} with head {m['head_hash']}")
    w.finish(m.get('erasures'))
    check_anchors(w, anchors)
    return w


def check_anchors(w, anchors):
    for a in anchors:
        a = a.strip().lower()
        if a not in w.hashes:
            raise Broken(None, f'the anchored head {a} is not in the chain: the chain was rewritten or cut back')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument('--db', help='database name or postgres URL (psql -d)')
    src.add_argument('--export', help='a folder written by export_log.py')
    ap.add_argument('--anchor', action='append', default=[], help='a published head hash that must be in the chain')
    ap.add_argument('--schema', default='public', help='the core schema (default public)')
    a = ap.parse_args(argv)
    try:
        w = verify_db(a.db, a.anchor, a.schema) if a.db else verify_export(a.export, a.anchor)
    except Broken as e:
        print(e)
        return 1
    except (ConnectionError, OSError, ValueError, KeyError) as e:
        print(f'verify_chain: {e}', file=sys.stderr)
        return 2
    print(f'chain intact: {w.count} links through seq {w.seq}, head {w.head}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
