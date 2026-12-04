"""INT-023: the one reconciliation report shape every loader of a staging run writes, whatever the target.

    {"shape": "staging-reconciliation/1", "entity": "account", "target": "business_central" | "blueprint",
     "mode": "dry_run" | "apply", "run_id": "...", "table": "finance.ledger_account",
     "source_rows": 42, "source_sha256": "<the staged file's sha256 from manifest.json>",
     "to_create": 40, "to_update": 0, "unchanged": 1, "rejected": {"<reason>": 1}, "balanced": true}

source_rows and source_sha256 come from the run's manifest, so two loaders of the same run report the same source
counts. balanced says every staged row is accounted for: to_create + to_update + unchanged + rejected = source_rows.
The report holds counts and reasons only, never staged values. migrate/src/reconciliation.js writes the same shape.
"""
SHAPE = 'staging-reconciliation/1'
KEYS = ('shape', 'entity', 'target', 'mode', 'run_id', 'table', 'source_rows', 'source_sha256',
        'to_create', 'to_update', 'unchanged', 'rejected', 'balanced')


def report(*, entity, target, mode, run_id, table, manifest_entry, to_create, to_update, unchanged, rejected):
    rejected = {k: int(v) for k, v in sorted(rejected.items()) if v}
    rows = int(manifest_entry['rows'])
    return {'shape': SHAPE, 'entity': entity, 'target': target, 'mode': mode, 'run_id': run_id, 'table': table,
            'source_rows': rows, 'source_sha256': manifest_entry['sha256'],
            'to_create': int(to_create), 'to_update': int(to_update), 'unchanged': int(unchanged), 'rejected': rejected,
            'balanced': int(to_create) + int(to_update) + int(unchanged) + sum(rejected.values()) == rows}


def problems(r: dict) -> list:
    """Why a report is not in the shared shape (empty when it is)."""
    out = [f'missing {k}' for k in KEYS if k not in r]
    out += [f'unexpected {k}' for k in r if k not in KEYS]
    if r.get('shape') != SHAPE:
        out.append('wrong shape')
    if r.get('target') not in ('business_central', 'blueprint'):
        out.append('unknown target')
    if r.get('mode') not in ('dry_run', 'apply'):
        out.append('unknown mode')
    for k in ('source_rows', 'to_create', 'to_update', 'unchanged'):
        if not isinstance(r.get(k), int) or isinstance(r.get(k), bool) or r.get(k) < 0:
            out.append(f'{k} is not a count')
    rej = r.get('rejected')
    if not isinstance(rej, dict) or not all(isinstance(v, int) and v > 0 for v in rej.values()):
        out.append('rejected is not reason -> count')
    elif not out:
        total = r['to_create'] + r['to_update'] + r['unchanged'] + sum(rej.values())
        if r.get('balanced') is not (total == r['source_rows']):
            out.append('balanced does not match the counts')
    return out
