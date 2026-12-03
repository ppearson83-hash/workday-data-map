#!/usr/bin/env python3
"""SEC-007: verify the audit chain over event_log and sod_audit, and name the first broken link.

    python3 security/audit/verify_chain.py --db <dbname or postgres URL>            # live database
    python3 security/audit/verify_chain.py --export <dir>                           # an export (export_log.py)
    ... --anchor <hex>                    also require a published head hash to be in the chain (repeatable)

Each link is row_hash = sha256(prev_hash || canonical text of the row); the first prev_hash is 32 zero bytes
(blueprint/core/migrations/0046_tamper_evident_log.sql). Against the live database it also rebuilds each row's
canonical text from the row itself (core_audit_text_event / core_audit_text_sod), so an edited row, an edited
link, a missing link, a deleted row or a gap in seq all fail. Against an export it checks the manifest's segment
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

LINKS_SQL = """
select json_build_object(
  'seq', c.seq, 'log', c.log, 'row_id', c.row_id, 'text_version', c.text_version,
  'prev_hash', encode(c.prev_hash, 'hex'), 'row_hash', encode(c.row_hash, 'hex'),
  'text', case when c.log = 'event_log' and e.id is not null then core_audit_text_event(e)
                when c.log = 'sod_audit' and s.id is not null then core_audit_text_sod(s) end)
from audit_chain c
left join event_log e on c.log = 'event_log' and e.id = c.row_id
left join sod_audit s on c.log = 'sod_audit' and s.id = c.row_id
where c.seq > {after}
order by c.seq
"""
UNCHAINED_SQL = """
select json_build_object('log', x.log, 'row_id', x.id) from (
  select 'event_log' as log, e.id from event_log e
   where not exists (select 1 from audit_chain c where c.log = 'event_log' and c.row_id = e.id)
  union all
  select 'sod_audit', s.id from sod_audit s
   where not exists (select 1 from audit_chain c where c.log = 'sod_audit' and c.row_id = s.id)
) x order by x.log, x.id limit 1
"""


class Broken(Exception):
    def __init__(self, link, why):
        self.link, self.why = link, why
        where = f"seq {link['seq']} ({link['log']} row {link['row_id']})" if link and 'seq' in link else \
            (f"{link['log']} row {link['row_id']}" if link else 'the chain')
        super().__init__(f'first broken link: {where}: {why}')


def psql_lines(db, sql):
    """Run one query through psql and yield its rows (one JSON value per line)."""
    cmd = ['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', db, '-c', sql]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
    for line in p.stdout:
        line = line.rstrip('\n')
        if line:
            yield line
    err = p.stderr.read()
    if p.wait() != 0:
        raise ConnectionError(err.strip() or f'psql exited {p.returncode}')


def link_hash(prev_hex, canon):
    return hashlib.sha256(bytes.fromhex(prev_hex) + canon.encode('utf-8')).hexdigest()


class Walker:
    """Checks links in seq order; remembers the head and every hash seen (for anchors)."""

    def __init__(self, start_seq=0, start_prev=GENESIS, keep_hashes=False):
        self.seq, self.head, self.count = start_seq, start_prev, 0
        self.hashes = set() if keep_hashes else None

    def add(self, link):
        if link['seq'] != self.seq + 1:
            raise Broken(link, f"seq jumps from {self.seq} to {link['seq']} (a link is missing)")
        if link['prev_hash'] != self.head:
            raise Broken(link, 'prev_hash is not the previous link\'s hash')
        if link.get('text') is None:
            raise Broken(link, 'the row it links is missing')
        if link_hash(link['prev_hash'], link['text']) != link['row_hash']:
            raise Broken(link, 'the row does not match its hash (the row or the link was changed)')
        self.seq, self.head, self.count = link['seq'], link['row_hash'], self.count + 1
        if self.hashes is not None:
            self.hashes.add(link['row_hash'])


def verify_db(db, anchors=()):
    w = Walker(keep_hashes=bool(anchors))
    for line in psql_lines(db, LINKS_SQL.format(after=0)):
        w.add(json.loads(line))
    for line in psql_lines(db, UNCHAINED_SQL):
        raise Broken(json.loads(line), 'the row has no link in the chain')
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
    a = ap.parse_args(argv)
    try:
        w = verify_db(a.db, a.anchor) if a.db else verify_export(a.export, a.anchor)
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
