#!/usr/bin/env python3
"""SEC-020: the staff notice for an assessment pull, written from the run configuration.

It names the packs, the fields read about each person, who runs the pull, where the extract is held and the date it
is deleted. The gate (pull_gate.py) refuses to extract until the notice is recorded as issued: an issue date on or before
the run, the issuer, and the hash of the exact text issued. Changing the packs, the runner, the store or the date
changes the text, so the notice has to be issued again.

    python3 security/pull_gate/pull_notice.py render run.json > notice.md
    python3 security/pull_gate/pull_notice.py issue run.json --issued-on 2026-12-03 --issuer "HR Director"
"""
import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_plan as planmod  # noqa: E402

# Tables whose rows are about one person; everything else is about the organisation or its setup. A table counts as
# personal when it is named here, starts with one of these words, or holds a column pointing at a worker.
PERSON_TABLES = {'worker', 'position', 'performance_review', 'role_assignment', 'time_block', 'person', 'employee',
                 'contingent_worker', 'candidate', 'applicant', 'pre_hire', 'student', 'compensation', 'payroll',
                 'absence', 'time_off', 'expense', 'journal', 'customer_contract'}


_POINTS = {}


def _points_at_worker(data):
    """{table: {columns that point at a worker}} from the catalog, read once."""
    if data not in _POINTS:
        import duckdb
        out = {}
        for t, c in duckdb.connect().execute(
                f"select table_name, column_name from read_parquet('{data / 'columns.parquet'}') where "
                "list_contains(ref_tables, 'worker') or column_name in ('worker', 'employee', 'person')").fetchall():
            out.setdefault(t, set()).add(c)
        _POINTS[data] = out
    return _POINTS[data]


def personal(table, column=None, data=planmod.DATA):
    """A field is about a person when its table is (named above), or the field itself points at a worker. A whole
    table is about people when it is named above or any of its columns points at a worker."""
    if table in PERSON_TABLES or any(table.startswith(p + '_') for p in PERSON_TABLES):
        return True
    cols = _points_at_worker(data).get(table, set())
    return bool(cols) if column is None else column in cols


def field_labels(fields, data=planmod.DATA):
    import duckdb
    if not fields:
        return {}
    rows = duckdb.connect().execute(
        f"select table_name || '.' || column_name, field from read_parquet('{data / 'columns.parquet'}')").fetchall()
    labels = dict(rows)
    # SEC-043: a source field's label only where the catalog has none (an entry never relabels a catalog field)
    labels.update({e['field']: e['label'] for e in planmod.load_source_fields()
                   if e.get('label') and e['field'] not in labels})
    return {f: labels.get(f) or f.split('.', 1)[1].replace('_', ' ') for f in fields}


def pack_label(p):
    return f"tenant health ({p.split(':', 1)[1].replace('_', ' ')})" if p.startswith('health:') else p.lower()


def scope_lines(config):
    """The run's own statement of what its reads take (config read_scope, ASM-025), when the catalogue's field names
    above say less than the read does: whose records, every field selected and the field a filter uses. A run file
    without read_scope gives the same notice as before."""
    scope = config.get('read_scope') or []
    if not scope:
        return []
    return ['## Exactly what this run reads', '',
            'The lists above name fields as the check catalogue holds them. The read itself is wider or narrower than '
            'those names suggest, so it is stated here in full:', '', *[f'- {s}' for s in scope], '']


def refuse_personal_source_fields(data=planmod.DATA):
    """SEC-043: a source field the catalog classes as about a person never enters a plan, whatever it says."""
    for e in planmod.load_source_fields():
        if personal(e['table'], e['column'], data):
            raise ValueError(f"source_fields.json: {e['field']} is about a person; it cannot be added to a plan")


def render(config, plan):
    refuse_personal_source_fields()
    labels = field_labels(plan['fields'])
    pers = {t for t in plan['tables'] if personal(t)}
    person = [f for f in plan['fields'] if personal(*f.split('.', 1))]
    org = [f for f in plan['fields'] if f not in person]
    whole = lambda ts: [f"- every field of the {t.replace('_', ' ')} records it needs (`{t}`)" for t in ts]
    unresolved = sorted({u for us in plan['unresolved'].values() for u in us})
    extra = config.get('data_source_domains') or []
    extra_text = ''.join(f", and {d['domain']} for the data source {d['source']}" for d in extra)
    r, s = config['runner'], config['store']
    lines = [
        f"# Notice to staff: {config['organisation']} workforce assessment",
        '',
        f"{config['organisation']} will read some of the information Workday holds about you for an assessment of "
        f"{', '.join(pack_label(p) for p in plan['packs'])}. This notice says what is read, who reads it, where it is kept and "
        'when it is deleted. It is issued before anything is read.',
        '',
        '## What is read about each person',
        '',
        *([f"- {labels[f]} (`{f}`)" for f in person] + whole(sorted(set(plan['tables']) & pers))
          or ['- Nothing about individual people.']),
        *(['', 'The checks also use the following where Workday holds them (the map cannot place them in one field):', '',
           *[f'- {u}' for u in unresolved]] if unresolved else []),
        '',
        '## What is read about the organisation',
        '',
        *([f"- {labels[f]} (`{f}`)" for f in org] + whole(sorted(set(plan['tables']) - pers))
          or ['- Nothing beyond the items above.']),
        '',
        *scope_lines(config),
        '## Who runs it',
        '',
        f"{r['role']} at {r['organisation']}, through an integration user that {config['organisation']} created and "
        f"controls (`{r['integration_user']}`). It can only read, and only the data above, from one Workday tenant "
        f"(`{config['tenant']['name']}` at `{config['tenant']['host']}`), with the Workday permissions "
        f"{', '.join(d['domain'] for d in plan['domains'])}"
        f"{extra_text}.",
        '',
        '## Where it is kept and when it is deleted',
        '',
        f"The extract is held in {s['held_at']}. It is not published and is deleted by {s['delete_by']}. "
        'A signed record of what was read (which records and fields, and how many rows, but no one\'s data) is kept by '
        f"{config['organisation']}.",
        '',
        f"Questions: {config['contact']}.",
        '',
        f"Run {config['run_id']}. Checks covered: {', '.join(c for c in plan['checks'] if c not in plan.get('not_read', {}))}.",
    ]
    return '\n'.join(lines) + '\n'


def text_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def issue(config, plan, issued_on, issuer):
    dt.date.fromisoformat(issued_on)
    if not issuer.strip():
        raise ValueError('name who issued the notice')
    config = json.loads(json.dumps(config))
    config['notice'] = {'issued_on': issued_on, 'issuer': issuer.strip(), 'notice_sha256': text_hash(render(config, plan))}
    return config


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['render', 'issue'])
    ap.add_argument('config')
    ap.add_argument('--issued-on')
    ap.add_argument('--issuer')
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from pull_gate import load_config
    config = load_config(a.config)
    plan = planmod.build_plan(config['packs'])
    if a.cmd == 'render':
        sys.stdout.write(render(config, plan))
        return 0
    if not (a.issued_on and a.issuer):
        ap.error('issue needs --issued-on and --issuer')
    out = issue(config, plan, a.issued_on, a.issuer)
    Path(a.config).write_text(json.dumps(out, indent=1) + '\n')
    print(f"recorded: issued {out['notice']['issued_on']} by {out['notice']['issuer']}, text sha256 {out['notice']['notice_sha256']}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
