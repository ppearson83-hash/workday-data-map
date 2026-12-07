#!/usr/bin/env python3
"""SEC-007: export the audit chain as gzipped JSONL segments plus a manifest, for a store the app cannot write.

    python3 security/audit/export_log.py --db <dbname or URL> --out <dir> [--full] [--segment-rows N] [--mark]

Each line is one link: seq, log, row_id, text_version, prev_hash, row_hash and the row's canonical text (the exact
text the hash covers), so security/audit/verify_chain.py --export <dir> checks it with no database. The manifest
(manifest.json) names the range, the hash before it (start_prev_hash), the head hash, each segment's sha256 and the
erasure register (SEC-011: ids, dates and counts, so an erasure is on record outside the database).

By default an export starts after the last one recorded in audit_export_mark; --full starts at seq 1. With --mark it
records this export through core_audit_export_mark (execute: core_audit_export), which checks the head is the
chain's own hash. Connect as a login granted core_audit_export. The canonical text holds tenant data: seal the
folder (timeline/seal.sh) before it leaves the machine. Prints counts and hashes only.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from verify_chain import FORMAT, GENESIS, REGISTER_SQL, Walker, Broken, ident, links_sql, psql_lines  # noqa: E402

LAST_MARK_SQL = "select json_build_object('seq', m.through_seq, 'hash', encode(m.head_hash, 'hex')) " \
                "from audit_export_mark m order by m.through_seq desc, m.id desc limit 1"


def sql_text(v):
    return "'" + str(v).replace("'", "''") + "'"


def export(db, out, full=False, segment_rows=50000, mark=False):
    os.makedirs(out, exist_ok=True)
    after, prev = 0, GENESIS
    if not full:
        for line in psql_lines(db, LAST_MARK_SQL):
            m = json.loads(line)
            after, prev = m['seq'], m['hash']
    # Every link is checked as it is written (its hash and its place), so an export never carries a broken chain.
    w = Walker(start_seq=after, start_prev=prev)
    segments, f, seg = [], None, None

    def close():
        f.close()
        with open(os.path.join(out, seg['file']), 'rb') as g:
            seg['sha256'] = hashlib.sha256(g.read()).hexdigest()
        segments.append(seg)

    for line in psql_lines(db, links_sql(after)):
        link = json.loads(line)
        w.add(link)
        if f is None or seg['rows'] >= segment_rows:
            if f is not None:
                close()
            seg = {'file': f'segment-{len(segments) + 1:05d}.jsonl.gz', 'from_seq': link['seq'], 'rows': 0}
            # mtime 0: the same links always give the same bytes, so the sha256 is reproducible.
            f = gzip.GzipFile(os.path.join(out, seg['file']), 'wb', mtime=0)
        f.write((json.dumps(link, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
        seg['rows'] += 1
        seg['through_seq'] = link['seq']
    if f is not None:
        close()
    # The erasure register goes with every export (ids, dates and counts, never a name), so an erasure is on record
    # outside the database; the verifier checks it against the chained erasure events.
    erasures = [json.loads(line)['register'] for line in psql_lines(db, REGISTER_SQL.format(s=ident('public')))]
    w.finish(erasures)
    manifest = {'format': FORMAT, 'from_seq': after + 1, 'through_seq': w.seq, 'start_prev_hash': prev,
                'head_hash': w.head, 'rows': w.count, 'segments': segments, 'erasures': erasures}
    body = json.dumps(manifest, indent=1, sort_keys=True) + '\n'
    with open(os.path.join(out, 'manifest.json'), 'w', encoding='utf-8') as g:
        g.write(body)
    manifest['manifest_sha256'] = hashlib.sha256(body.encode('utf-8')).hexdigest()
    if mark and w.count:
        list(psql_lines(db, f"select core_audit_export_mark({int(w.seq)}, {sql_text(w.head)}, {int(w.count)}, "
                            f"{sql_text(manifest['manifest_sha256'])})"))
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--db', required=True, help='database name or postgres URL (psql -d)')
    ap.add_argument('--out', required=True, help='folder to write the segments and manifest.json into')
    ap.add_argument('--full', action='store_true', help='start at seq 1, not after the last recorded export')
    ap.add_argument('--segment-rows', type=int, default=50000)
    ap.add_argument('--mark', action='store_true', help='record the export in audit_export_mark')
    a = ap.parse_args(argv)
    try:
        m = export(a.db, a.out, a.full, a.segment_rows, a.mark)
    except Broken as e:
        print(f'export refused, {e}')
        return 1
    except (ConnectionError, OSError) as e:
        print(f'export_log: {e}', file=sys.stderr)
        return 2
    print(f"exported {m['rows']} links (seq {m['from_seq']}..{m['through_seq']}) in {len(m['segments'])} segments, "
          f"head {m['head_hash']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
