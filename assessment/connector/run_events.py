#!/usr/bin/env python3
"""ASM-025: shape the event extracts of a fetched pull and run the events pack on them, offline, in a private store.

    python3 assessment/connector/run_events.py <store_dir> [<another pull's store_dir> ...]

Each <store_dir> is one pull (extract/*.jsonl, reads.json, pull_record.json). A gated pull makes one WQL read, so the
business process read and the ledger period read arrive as two pulls: name both and their tables are run together.
An extract is matched to a mapping (assessment/events/mappings/) by the data source its read list names, or by a
file called extract/<data source>.jsonl, or extract/<table>.jsonl for the table's primary mapping. A table with two
mappings (step-level and instance-level business process rows, say) is shaped with the mapping of the source that
was read; two extracts for one table are refused. Everything is written under the FIRST store:

    events/<table>.tsv           the shaped tables (tenant data; approvers and instances are salted keys)
    events/approver_salt         the private salt of those keys (mode 0600)
    events_limits.md, .json      what was shaped, from which fields, and the limits: names and types only
    events_detail.json           row and drop counts (tenant numbers: stays here)
    results/events.json          the pack's results
    results/events_report.md     the same as a report
    events_summary.json          the run date, each table's state and the files written
    snapshot/<id>/               a frozen, hash-checked snapshot of all of it with the first pull's extract, read list
                                 and record, kept until the run file's delete_by date
    snapshot/<id>-pullN/         the same three files of each further pull, in a snapshot folder of its own

The run date is the day the latest of the named pulls finished (its signed record), so every table is aged to one
date; with no record, today. What the rows cannot support is written as not assessable, with the reason
(event_extract.qualify): BP-02 on instance-level business process rows, BP-06 on step-level ones, FIN-03 when the
source read has no period end. A lookup read beside a source (ASM-029: the fiscal periods whose end dates the period
close source is joined to) is found as extract/<its data source>.jsonl in any of the stores.

If the first store holds shaped/people.tsv (run_local.py), its workers are loaded beside the tables, and no worker id
may appear in any table. It makes no network request and prints file names and fixed words, never a number or a
value. Every store must be outside every git work tree and every public/ folder.

A holiday calendar (ASM-027) is the customer's own file, holidays.csv in the first store, one YYYY-MM-DD date a line (an optional
first line "date"); anything else is refused before a file is written, and the file goes into the snapshot. With it,
BP-02 counts a wait in business days (weekdays that are not holidays) and calls more than 5 a working week; without
it, calendar days and more than 7. The report says which. The weekend is Saturday and Sunday.
"""
import datetime as dt
import json
import re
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
PARTIAL = 'events_partial.json'     # written by demo_pull.pull_with_lookups when a read failed or the lookup was capped
WHO = {c['id']: c.get('who_can_fix') for c in json.loads(PACK.read_text())['checks']}    # roles, never names


HOLIDAYS = 'holidays.csv'


def read_holidays(store):
    """The customer's holiday calendar (ASM-027): holidays.csv in the first store, one YYYY-MM-DD date a line (a
    header line and blank lines are skipped). With it, waits count business days; without it, calendar days."""
    path = Path(store) / HOLIDAYS
    if not path.is_file():
        return []
    out = []
    lines = path.read_text(encoding='utf-8-sig').splitlines()      # utf-8-sig: a spreadsheet's byte-order mark is not a header
    for n, line in enumerate(lines):
        v = line.split(',', 1)[0].strip()
        if not v or (n == 0 and v.lower() in ('date', 'holiday', 'holiday_date')):
            continue
        try:
            ok = bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', v)) and dt.date.fromisoformat(v)
        except ValueError:
            ok = False
        if not ok:
            raise Refused(f'{HOLIDAYS}: every line must start with a date written YYYY-MM-DD (an optional first line "date")')
        out.append({'holiday_date': v})
    return out


def _base(data_source):
    return data_source.split('(', 1)[0]


def find_extracts(store, mappings):
    """({table: (extract file, the mapping of the source it was read from)}, the tables whose read had a WHERE
    window) for one pull store. mappings: every mapping (event_extract.load_all)."""
    by_source = {_base(m['data_source']): m for m in mappings}
    folder, found, windowed = store / 'extract', {}, set()

    def add(m, p):
        if m['table'] in found and found[m['table']][0] != p:
            raise Refused(f"two extracts for {m['table']}: name each pull once")
        found[m['table']] = (p, m)

    reads = store / 'reads.json'
    if reads.is_file():
        for r in json.loads(reads.read_text()).get('reads', []):
            froms = cx.planmod.wql_froms(r.get('query') or '') if not r.get('skip') else []
            p = folder / cx.extract_name(r.get('source', ''))
            if len(froms) == 1 and froms[0] in by_source and p.is_file():
                add(by_source[froms[0]], p)
                if re.search(r'(?i)\swhere\s', r['query']):
                    windowed.add(by_source[froms[0]]['table'])
    for source, m in by_source.items():
        for name in ((source,) if m.get('secondary') else (source, m['table'])):
            p = folder / f'{name}.jsonl'
            if p.is_file() and not (m['table'] in found and found[m['table']][1] is m):
                add(m, p)
    return found, windowed


def find_joins(store, lookups):
    """{join lookup name: extract file} in one pull store: extract/<the lookup's data source>.jsonl (ASM-029)."""
    out = {}
    for name, lk in lookups.items():
        p = store / 'extract' / f"{lk['data_source']}.jsonl"
        if lk['kind'] == 'join' and p.is_file():
            out[name] = p
    return out


def finished(store):
    """The day a pull finished, from its signed record, or None."""
    rec = store / 'pull_record.json'
    return json.loads(rec.read_text())['finished'][:10] if rec.is_file() else None


def render(res, tables):
    """The events report: its own heading (no worker count: these checks are about processes, periods and hours),
    each check with its finding or the reason it could not be assessed, and the detail of red and amber checks."""
    rs = res['results']
    count = {st: sum(r['status'] == st for r in rs) for st in report.RANK}
    out = [f"# Process, close and services (events pack), as of {res['as_of']}", '',
           f"{len(rs)} checks: **{count['red']} red, {count['amber']} amber**, {count['green']} green, "
           f"{count['not_assessable']} not assessable.", '',
           'Event tables: ' + ', '.join(f'`{t}` {state}' for t, state in tables.items()) + '. What each table is built '
           'from, and its limits, is in `events_limits.md`.']
    for r in report.ordered(rs):
        out += ['', f"## {report.ICON[r['status']]}: {r['title']} ({r['catalogue_ref']})", '', f'**Found:** {report.finding(r)}']
        if r.get('note') and r['status'] != 'not_assessable':
            out += ['', f"**Read this figure with care:** {r['note']}."]
        if r['status'] in ('red', 'amber'):
            out += ['', f"**Why it matters:** {r['why_it_matters']}", '', f"**What to do:** {r['fix_hint']}"]
            if WHO.get(r['id']):
                out += ['', f"**Who can fix it:** {WHO[r['id']]}"]
            if r.get('detail'):
                keys = list(r['detail'][0])
                out += ['', '| ' + ' | '.join(k.replace('_', ' ') for k in keys) + ' |', '|' + '---|' * len(keys)]
                out += ['| ' + ' | '.join(report.fmt(d.get(k)) for k in keys) + ' |' for d in r['detail']]
        if r.get('suppressed_groups'):
            out += ['', f"{r['suppressed_groups']} group(s) hidden to protect individuals."]
    return '\n'.join(out) + '\n'


def run(store_dirs, mappings_dir=None, today=None):
    """Shape, run the pack, write the files and the frozen snapshot. Returns (names written, relative to the first
    store; status)."""
    stores = [run_local.private_dir(s) for s in store_dirs]
    store = stores[0]
    every = evx.load_all(mappings_dir or evx.MAPPINGS)
    mappings = {m['table']: m for m in every if not m.get('secondary')}      # the primary one, unless a pull read another
    files, windowed, origin = {}, set(), {}
    lookups, join_files = evx.load_lookups(), {}
    for s in stores:
        for name, p in find_joins(s, lookups).items():
            if name in join_files:
                raise Refused(f'two extracts for the {name} lookup: name each pull once')
            join_files[name] = p
        found, win = find_extracts(s, every)
        windowed |= win
        for table, (p, m) in found.items():
            if table in files:
                raise Refused(f'two extracts for {table}: name each pull once')
            files[table], origin[table], mappings[table] = p, s, m
    if not files:
        raise Refused('no event extract in the store: the pull read none of the sources the event mappings name')
    holidays = read_holidays(store)      # refused here, before anything is written
    people = store / 'shaped' / 'people.tsv'
    workers = engine.read_tsv(people) if people.is_file() else []
    try:
        salt = evx.load_salt(store / 'events')
        joins = {n: evx.read_lookup(evx.read_jsonl(p), lookups[n]) for n, p in join_files.items()}
        tables, observed = evx.shape({t: evx.read_jsonl(p) for t, p in files.items()}, mappings, salt,
                                     worker_ids={w.get('id') for w in workers}, joins=joins)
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

    # One run date for every table: the day the LATEST of the pulls finished, so no open item is aged to a day
    # before another pull's rows were read. Without any pull record, today.
    ends = [d for d in map(finished, stores) if d]
    as_of = max(ends) if ends else (today or dt.date.today()).isoformat()
    status = {'events': 'ok', 'tables': {e['table']: e['state'] for e in entries}}
    status['tables']['holiday'] = 'supplied' if holidays else 'not supplied'
    try:
        # read back from the files, so the run is on exactly what the store holds
        extra = {t: evx.read_table(store / 'events' / f'{t}.tsv') for t in tables}
        if holidays:
            extra['holiday'] = holidays
        res = evx.qualify(engine.run_pack(json.loads(PACK.read_text()), workers, as_of, extra=extra), observed, windowed,
                          partial={'period_close'} if any((s / PARTIAL).is_file() for s in stores) else ())
        out('results/events.json', json.dumps(res, indent=1) + '\n')
        out('results/events_report.md', render(res, status['tables']))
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
    # The snapshot store keeps plain file names, and two pulls name their extract, read list and record alike. So
    # the outputs go into one snapshot with the first pull's own files, and every further pull gets a snapshot folder
    # of its own beside it: nothing is dropped and no file of one pull can be taken for another's.
    snaps = storemod.root(str(store / 'snapshot'))
    name = cfg.get('run_id') or store.name
    for n, s in enumerate(stores, 1):
        own = [p for p in (s / 'pull_record.json', s / 'reads.json') if p.is_file()]
        own += [p for t, p in files.items() if origin[t] == s] + [p for p in join_files.values() if p.parent.parent == s]
        keep = ([store / w for w in written] if n == 1 else []) + own
        if n == 1 and holidays:
            keep.append(store / HOLIDAYS)     # BP-02 counted business days from it: the snapshot must replay the same
        if keep:
            snap = storemod.put(snaps, f'{name}-events' + ('' if n == 1 else f'-pull{n}'), keep, days=max(days, 1),
                                freeze_now=True, note=f'tenant pull {n} of {len(stores)}, event tables shaped and assessed (ASM-025)')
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
