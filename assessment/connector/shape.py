#!/usr/bin/env python3
"""ASM-023: shape a connector extract (WQL rows as JSONL) into the assessment engine's rows.

The connector (connector.py, ASM-004) writes what the tenant returned, one JSON object per row: text, numbers held as
text, instances ({"descriptor", "id"}), lists of instances and currency amounts ({"currency", "value"}). The engine
(assessment/engine.py) wants one flat row per worker in SCHEMA. A mapping file (demo/people_wql.json) names, for each
engine column, the WQL field and how to take a value from it. A column with no field, or a field the tenant did not
return, is None in every row and is listed in the diff report.

The diff report compares what came back with what the synthetic tenant (assessment/synthetic.py) gives the engine:
every engine column that is empty, partly empty, or arrived as a different type. It holds column names, field names
and types only, never a value, a count or a name from the tenant, so it may be committed.

    python3 assessment/connector/shape.py extract.jsonl people.tsv [--mapping FILE] [--levels level_map.json] [--report diff.md]

Stdlib only. Keep the extract and the TSV outside the repository (run_local.py refuses a path inside one).
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402
import synthetic  # noqa: E402

MAPPING = HERE / 'demo' / 'people_wql.json'
COLUMNS = engine.SCHEMA + engine.OPTIONAL
DATE = re.compile(r'^(\d{4}-\d{2}-\d{2})')
LEADING = re.compile(r'^\s*(\d+(?:\.\d+)?)')
ALIAS = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def load_mapping(path=MAPPING):
    m = json.loads(Path(path).read_text())
    cols = m.get('columns') or {}
    bad = [c for c in cols if c not in COLUMNS] + [c for c in COLUMNS if c not in cols]
    for c, spec in cols.items():
        f = spec.get('field')
        if f is not None and (not ALIAS.match(str(f)) or spec.get('take') not in TAKES):
            bad.append(c)
    if bad or not ALIAS.match(str(m.get('data_source', ''))):
        raise ValueError(f'mapping {Path(path).name}: every engine column needs an entry with a WQL field alias and a '
                         f'known take (or field null), and a data_source: {sorted(set(bad))}')
    return m


def fields(mapping):
    """The WQL fields the mapping reads, once each, in engine column order."""
    out = []
    for c in COLUMNS:
        f = mapping['columns'][c].get('field')
        if f and f not in out:
            out.append(f)
    return out


def query(mapping):
    """The one WQL query for this mapping: named fields only (the connector refuses *)."""
    return f"SELECT {', '.join(fields(mapping))} FROM {mapping['data_source']}"


# ---------------------------------------------------------------- taking a value ----------------------------------

def _text(v):
    if isinstance(v, bool) or v is None or isinstance(v, (dict, list)):
        return None
    s = str(v).strip()
    return s or None


def _instance(v, key):
    if isinstance(v, list):
        v = v[0] if v else None
    return _text(v.get(key)) if isinstance(v, dict) else None


def _number(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).strip().replace(',', ''))
    except ValueError:
        return None


def _leading(v, levels=None):
    """A level or rating held as a number, or as an instance whose label starts with one ('5 Manager'). A label with
    no number is looked up in the private level map; without an entry it stays unknown."""
    n = _number(v) if not isinstance(v, (dict, list)) else None
    if n is not None:
        return n
    label = _instance(v, 'descriptor') if isinstance(v, (dict, list)) else _text(v)
    if label is None:
        return None
    if levels and label in levels:
        return _number(levels[label])
    m = LEADING.match(label)
    return float(m.group(1)) if m else None


def _amount(v):
    return _number(v.get('value')) if isinstance(v, dict) else _number(v)


def _fraction(v):
    """FTE as a fraction of full time: Workday reports hold it as 1 or as 100 (per cent)."""
    n = _number(v)
    return None if n is None else (n / 100 if n > 1.5 else n)


def _flag(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    s = (_text(v) or '').lower()
    return 1.0 if s in ('1', 'true', 'yes', 'y') else 0.0 if s in ('0', 'false', 'no', 'n') else None


def _date(v):
    m = DATE.match(_text(v) or '')
    return m.group(1) if m else None


TAKES = {
    'text': lambda v, lv: _text(v),
    'id': lambda v, lv: _instance(v, 'id'),
    'first_id': lambda v, lv: _instance(v, 'id'),
    'descriptor': lambda v, lv: _instance(v, 'descriptor'),
    'first_descriptor': lambda v, lv: _instance(v, 'descriptor'),
    'number': lambda v, lv: _number(v),
    'leading_number': _leading,
    'amount': lambda v, lv: _amount(v),
    'fraction': lambda v, lv: _fraction(v),
    'flag': lambda v, lv: _flag(v),
    'date': lambda v, lv: _date(v),
}


def source_type(v):
    """The type of a raw value as the tenant sent it, in words that hold no value."""
    if v is None or v == '' or v == []:
        return None
    if isinstance(v, bool):
        return 'boolean'
    if isinstance(v, (int, float)):
        return 'number'
    if isinstance(v, list):
        return 'list of ' + (source_type(v[0]) or 'nothing') + 's'
    if isinstance(v, dict):
        return 'currency amount' if 'value' in v and 'descriptor' not in v else 'instance'
    s = str(v).strip()
    if DATE.match(s):
        return 'date'
    return 'number held as text' if _number(s) is not None else 'text'


def engine_type(column, v):
    if v is None:
        return None
    if column == 'hire_date':
        return 'date' if isinstance(v, str) and DATE.match(v) else 'text'
    return 'number' if isinstance(v, (int, float)) and not isinstance(v, bool) else 'text'


def expected_types():
    """What the synthetic tenant gives the engine for each column: the type the packs were written against."""
    rows, _ = synthetic.build()
    out = {}
    for c in COLUMNS:
        seen = {engine_type(c, r.get(c)) for r in rows} - {None}
        out[c] = sorted(seen)[0] if seen else None
    return out


# ---------------------------------------------------------------- shaping ----------------------------------------

def shape(raw_rows, mapping, levels=None):
    """(engine rows, observations). levels: {column: {label: number}} for labels that hold no number (private).
    A row without the id field is dropped; a repeated id keeps its first row.
    observations[column] = {'field', 'present', 'filled', 'unconverted', 'source_types', 'engine_types'}: counts for
    the private detail file and type names for the report."""
    cols = mapping['columns']
    obs = {c: {'field': cols[c].get('field'), 'present': 0, 'filled': 0, 'unconverted': 0, 'source_types': set(),
               'engine_types': set()} for c in COLUMNS}
    rows, seen, dropped = [], set(), {'no_id': 0, 'repeated_id': 0}
    id_spec = cols['id']
    for raw in raw_rows:
        rid = TAKES[id_spec['take']](raw.get(id_spec['field']), None) if id_spec.get('field') else None
        if rid is None:
            dropped['no_id'] += 1
            continue
        if rid in seen:
            dropped['repeated_id'] += 1
            continue
        seen.add(rid)
        row = {}
        for c in COLUMNS:
            spec, o = cols[c], obs[c]
            f = spec.get('field')
            v = None
            if f:
                rv = raw.get(f)
                st = source_type(rv)
                if st:
                    o['present'] += 1
                    o['source_types'].add(st)
                    v = TAKES[spec['take']](rv, (levels or {}).get(c))
                    if v is None:
                        o['unconverted'] += 1
            if v is not None:
                o['filled'] += 1
                o['engine_types'].add(engine_type(c, v))
            row[c] = v
        rows.append(row)
    return rows, {'rows': len(rows), 'dropped': dropped, 'columns': obs}


def unmapped_labels(raw_rows, mapping, levels=None):
    """{column: [labels]} a leading_number column could not turn into a number: what a private level map must hold.
    These are tenant values, so the result is only ever written to the private store."""
    out = {}
    for c, spec in mapping['columns'].items():
        if spec.get('field') and spec.get('take') == 'leading_number':
            labels = set()
            for raw in raw_rows:
                rv = raw.get(spec['field'])
                if source_type(rv) and _leading(rv, (levels or {}).get(c)) is None:
                    labels.add(_instance(rv, 'descriptor') if isinstance(rv, (dict, list)) else _text(rv))
            if labels - {None}:
                out[c] = sorted(labels - {None})
    return out


def diff(observed, mapping):
    """One entry per engine column, names and types only. state: full, partial or empty. differs: why the column is
    not what the synthetic tenant gives the engine."""
    want = expected_types()
    n = observed['rows']
    out = []
    for c in COLUMNS:
        o, spec = observed['columns'][c], mapping['columns'][c]
        state = 'empty' if not o['filled'] else 'full' if o['filled'] == n else 'partial'
        got_src, got_eng = sorted(o['source_types']), sorted(o['engine_types'])
        reasons = []
        if not spec.get('field'):
            reasons.append('not read')
        elif not o['present']:
            reasons.append('the tenant returned nothing for this field')
        if spec.get('field') and o['present'] and want[c] and any(_plain(t) != want[c] for t in got_src):
            reasons.append(f"arrives as {' or '.join(got_src)}, the synthetic tenant gives {want[c]}")
        if o['unconverted']:
            reasons.append('some values could not be converted')
        if got_eng and want[c] and got_eng != [want[c]]:
            reasons.append(f"after shaping it is {' or '.join(got_eng)}, not {want[c]}")
        if state == 'partial' and not reasons:
            reasons.append('blank for some workers')
        out.append({'column': c, 'optional': c in engine.OPTIONAL, 'wql_field': spec.get('field'),
                    'stands_for': spec.get('stands_for'), 'expected_type': want[c], 'source_types': got_src,
                    'engine_types': got_eng, 'state': state, 'differs': reasons, 'note': spec.get('note')})
    return out


def _plain(source):
    return {'number held as text': 'text'}.get(source, source)


def diff_markdown(entries, mapping):
    """The written diff: every engine column that came back empty, partly empty or as a different type."""
    lines = ['# Tenant extract against the synthetic tenant: engine columns', '',
             f"Read: `{query(mapping)}` (mapping `{Path(MAPPING).name}`). Expected types are what `assessment/synthetic.py` "
             'gives the engine. This file holds column names, field names and types only: no value, count or name from '
             'the tenant.', '',
             '## Columns that came back empty or with a different type', '',
             '| Engine column | WQL field | Plan field | Expected | Arrived as | After shaping | Filled | What differs |',
             '|---|---|---|---|---|---|---|---|']
    same = []
    for e in entries:
        if not e['differs'] and e['state'] == 'full':
            same.append(e['column'])
            continue
        why = '; '.join(e['differs']) + (f" ({e['note']})" if e['note'] else '')
        lines.append(f"| `{e['column']}`{' (optional)' if e['optional'] else ''} | {_code(e['wql_field'])} | {_code(e['stands_for'])} | "
                     f"{e['expected_type'] or '-'} | {', '.join(e['source_types']) or '-'} | {', '.join(e['engine_types']) or '-'} | "
                     f"{e['state']} | {why} |")
    lines += ['', '## Columns that match', '', ', '.join(f'`{c}`' for c in same) or 'None.', '']
    return '\n'.join(lines)


def _code(v):
    return f'`{v}`' if v else '-'


def read_jsonl(path):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def write_tsv(rows, path):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, COLUMNS, delimiter='\t', lineterminator='\n')
        w.writeheader()
        for r in rows:
            w.writerow({c: '' if r[c] is None else _cell(r[c]) for c in COLUMNS})


def _cell(v):
    if isinstance(v, float):
        return repr(int(v)) if v.is_integer() else repr(v)
    return re.sub(r'[\t\r\n]+', ' ', str(v))


def private_path(path):
    """Refuse an output path inside the repository, any git work tree or a public/ folder (the snapshot store's rule,
    without creating or changing the folder): the TSV holds tenant data."""
    import subprocess
    p = Path(path).expanduser().resolve()
    repo = HERE.parents[1]
    if p == repo or repo in p.parents:
        raise ValueError(f'{p} is inside the repository; write tenant data to a private folder outside it')
    if any(x.lower() == 'public' for x in p.parts):
        raise ValueError(f'{p} is under a public/ folder')
    probe = p.parent
    while not probe.exists():
        probe = probe.parent
    try:
        top = subprocess.run(['git', '-C', str(probe), 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
    except FileNotFoundError:
        return p        # no git on this machine: nothing can commit it either
    if top.returncode == 0 and top.stdout.strip():
        raise ValueError(f'{p} is inside a git work tree; pick a folder git does not track')
    if top.returncode != 0 and 'not a git repository' not in top.stderr:
        raise ValueError(f'cannot tell whether {p} is in a git work tree')
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('extract')
    ap.add_argument('out')
    ap.add_argument('--mapping', default=str(MAPPING))
    ap.add_argument('--levels', help='a private JSON file {column: {label: number}} for level or rating labels that hold no number')
    ap.add_argument('--report', help='write the diff report (names and types only) here')
    a = ap.parse_args(argv)
    try:
        for target in filter(None, (a.out, a.report)):      # checked before the extract is read or anything is written
            private_path(target)
    except ValueError as e:
        print(f'REFUSED: {e}', file=sys.stderr)
        return 1
    mapping = load_mapping(a.mapping)
    levels = json.loads(Path(a.levels).read_text()) if a.levels else None
    rows, observed = shape(read_jsonl(a.extract), mapping, levels)
    write_tsv(rows, a.out)
    if a.report:
        Path(a.report).write_text(diff_markdown(diff(observed, mapping), mapping))
    print(f'wrote {Path(a.out).name}' + (f' and {Path(a.report).name}' if a.report else ''))   # names, never counts
    return 0


if __name__ == '__main__':
    sys.exit(main())
