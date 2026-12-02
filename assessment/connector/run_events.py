#!/usr/bin/env python3
"""ASM-025: shape the event extracts of a fetched pull and run the events pack on them, offline, in a private store.

    python3 assessment/connector/run_events.py <store_dir> [<another pull's store_dir> ...]

Each <store_dir> is one pull (extract/*.jsonl, reads.json, pull_record.json). A gated pull makes one WQL read, so the
business process read and the ledger period read arrive as two pulls: name both and their tables are run together.
An extract is matched to a table's mapping (assessment/events/mappings/) by the data source its read list names, or
by a file called extract/<data source>.jsonl or extract/<table>.jsonl. Everything is written under the FIRST store:

    events/<table>.tsv           the shaped tables (tenant data; approvers and instances are salted keys)
    events/approver_salt         the private salt of those keys (mode 0600)
    events_limits.md, .json      what was shaped, from which fields, and the limits: names and types only
    events_detail.json           row and drop counts (tenant numbers: stays here)
    results/events.json          the pack's results
    results/events_report.md     the same as a report
    events_summary.json          the run date, each table's state and the files written
    snapshot/<id>/               a frozen, hash-checked snapshot of all of it, kept until the run file's delete_by date

If the first store holds shaped/people.tsv (run_local.py), its workers are loaded beside the tables, and no worker id
may appear in any table. It makes no network request and prints file names and fixed words, never a number or a
value. Every store must be outside every git work tree and every public/ folder.
"""
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'events'))
import connector as cx  # noqa: E402
import engine  # noqa: E402
import event_extract as evx  # noqa: E402
import report  # noqa: E402
import run_local  # noqa: E402

Refused, storemod = run_local.Refused, run_local.storemod
PACK = HERE.parent / 'packs' / 'events.json'


def _base(data_source):
    return data_source.split('(', 1)[0]


def find_extracts(store, mappings):
    """{table: extract file} for one pull store."""
    by_source = {_base(m['data_source']): t for t, m in mappings.items()}
    folder, found = store / 'extract', {}
    reads = store / 'reads.json'
    if reads.is_file():
        for r in json.loads(reads.read_text()).get('reads', []):
            froms = cx.planmod.wql_froms(r.get('query') or '') if not r.get('skip') else []
            p = folder / cx.extract_name(r.get('source', ''))
            if len(froms) == 1 and froms[0] in by_source and p.is_file():
                found[by_source[froms[0]]] = p
    for source, table in by_source.items():
        for name in (source, table):
            if table not in found and (folder / f'{name}.jsonl').is_file():
                found[table] = folder / f'{name}.jsonl'
    return found


def run(store_dirs, mappings_dir=None, today=None):
    """Shape, run the pack, write the files and the frozen snapshot. Returns (names written, relative to the first
    store; status)."""
    stores = [run_local.private_dir(s) for s in store_dirs]
    store = stores[0]
    mappings = evx.load_mappings(mappings_dir or evx.MAPPINGS)
    files = {}
    for s in stores:
        for table, p in find_extracts(s, mappings).items():
            if table in files:
                raise Refused(f'two extracts for {table}: name each pull once')
            files[table] = p
    if not files:
        raise Refused('no event extract in the store: the pull read none of the sources the event mappings name')
    people = store / 'shaped' / 'people.tsv'
    workers = engine.read_tsv(people) if people.is_file() else []
    try:
        salt = evx.load_salt(store / 'events')
        tables, observed = evx.shape({t: evx.read_jsonl(p) for t, p in files.items()}, mappings, salt,
                                     worker_ids={w.get('id') for w in workers})
    except evx.Refused as e:
        raise Refused(str(e)) from None
    written = []

    def out(rel, text):
        run_local._write(store / rel, text)
        written.append(rel)

    for table, rows in tables.items():
        evx.write_table(table, rows, store / 'events' / f'{table}.tsv')
        written.append(f'events/{table}.tsv')
    entries = evx.limits(observed, mappings)
    out('events_limits.md', evx.limits_markdown(entries))
    out('events_limits.json', json.dumps({'tables': entries}, indent=1) + '\n')
    out('events_detail.json', json.dumps(evx.detail(observed, tables), indent=1) + '\n')

    rec = store / 'pull_record.json'
    as_of = json.loads(rec.read_text())['finished'][:10] if rec.is_file() else (today or dt.date.today()).isoformat()
    status = {'events': 'ok', 'tables': {e['table']: e['state'] for e in entries}}
    try:
        # read back from the files, so the run is on exactly what the store holds
        extra = {t: evx.read_table(store / 'events' / f'{t}.tsv') for t in tables}
        res = engine.run_pack(json.loads(PACK.read_text()), workers, as_of, extra=extra)
        out('results/events.json', json.dumps(res, indent=1) + '\n')
        out('results/events_report.md', report.render(res))
    except Exception as e:  # noqa: BLE001 - the message may hold a tenant value, so it goes to the store, not the screen
        out('results/events.error.txt', f'{type(e).__name__}: {e}\n')
        status['events'] = 'failed'
    out('events_summary.json', json.dumps({'as_of': as_of, 'pack': status['events'], 'tables': status['tables'],
                                           'files': list(written)}, indent=1) + '\n')

    cfg_path = store / 'run.json'
    cfg = json.loads(cfg_path.read_text()) if cfg_path.is_file() else {}
    try:
        days = (dt.date.fromisoformat(cfg['store']['delete_by']) - storemod._today()).days
    except (KeyError, TypeError, ValueError):
        days = 30
    keep, names = [store / w for w in written], set()
    for p in (rec, store / 'reads.json', *files.values()):       # two pulls name their extract alike: keep the first
        if p.is_file() and p.name not in names:
            keep.append(p)
            names.add(p.name)
    snap = storemod.put(storemod.root(str(store / 'snapshot')), f"{cfg.get('run_id') or store.name}-events", keep,
                        days=max(days, 1), freeze_now=True, note='tenant pull, event tables shaped and assessed (ASM-025)')
    written.append(f"snapshot/{snap['id']}/")
    return written, status


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or any(a.startswith('-') for a in argv):
        print(__doc__)
        return 2
    try:
        written, status = run(argv)
    except Refused as e:
        print(f'REFUSED: {e}', file=sys.stderr)
        return 1
    for w in written:
        print(f'wrote {w}')
    for table, state in status['tables'].items():
        print(f'{table}: {state}')
    print(f"events pack: {status['events']}")
    return 0 if status['events'] == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
