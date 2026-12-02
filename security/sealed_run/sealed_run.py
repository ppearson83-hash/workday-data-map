#!/usr/bin/env python3
"""SEC-021: run the pay equity pack as a sealed job.

Pay equity needs gender, rating and pay per person, so the rule that keeps special-category data away from the
tooling (SEC-010) cannot apply to it. This is the narrow exception, and these are its conditions:

1. **Pseudonymous rows in.** `seal` keeps only the engine's own columns (no name, e-mail, date of birth or employee
   id) and replaces the worker id and manager id with an HMAC-SHA256 under a person key the customer supplies for the
   run and keeps. We never store it, so a person hash cannot be turned back into a person by us.
2. **A short-lived private store.** The sealed rows are written to a 0700 folder inside the private snapshot store
   (outside any repository, assessment/snapshots/store.py), read back by the engine, and destroyed when the run
   ends, whether it succeeded or not. The purge is then checked and its result and time go in the run record.
3. **Suppressed aggregates out.** Only checks at the `aggregate` or `organisation` level may run (no per-person
   evidence). Every group row kept has at least MIN_COHORT people, and the results are filed in the store.
4. **Differencing blocked.** Every released run is added to a ledger of aggregates (cells and populations, never
   people). A rerun that changes a check's parameters (a threshold) is refused. A rerun on a population that differs
   from a released one by fewer than MIN_COHORT people has its population-level figures withheld, and any cell whose
   size, women or men differ by fewer than MIN_COHORT has that cell merged into the suppressed count.

    python3 security/sealed_run/sealed_run.py run extract.tsv 2026-12-01 --store DIR --ledger acme-pay-equity
        (the person key comes from WDMAP_PERSON_KEY, at least 32 characters, kept by the customer)
"""
import argparse
import datetime as dt
import hashlib
import hmac
import importlib.util
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


engine = _load('sealed_assessment_engine', ROOT / 'assessment' / 'engine.py')
store = _load('sealed_snapshot_store', ROOT / 'assessment' / 'snapshots' / 'store.py')

MIN_COHORT = engine.MIN_COHORT
PACKS = ('pay_equity', 'data_quality')
COLUMNS = engine.SCHEMA + engine.OPTIONAL
# Catalog columns that name or identify a person directly. None may be in a pay equity check's data_needed.
DIRECT_IDENTIFIERS = re.compile(
    r'(^|_)(legal_name|preferred_name|first_name|last_name|full_name|name|email|e_mail|email_address|date_of_birth|'
    r'birth_date|dob|employee_id|worker_id|national_id|social_security|ssn|passport|phone|home_address|'
    r'username|user_name)($|_)')


class SealedRunError(Exception):
    pass


def person_hash(value, key):
    return hmac.new(key.encode(), str(value).encode(), hashlib.sha256).hexdigest()[:20]


def _key(key):
    if not key or len(key) < 32:
        raise SealedRunError('the person key (WDMAP_PERSON_KEY) must be at least 32 characters, supplied by the customer')
    return key


def seal(rows, key):
    """Engine columns only; worker and manager ids replaced by the customer's keyed hash."""
    key = _key(key)
    out = []
    for r in rows:
        x = {k: r.get(k) for k in COLUMNS if k in r}
        if not x.get('id'):
            raise SealedRunError('every row needs an id to hash')
        x['id'] = person_hash(x['id'], key)
        if x.get('manager'):
            x['manager'] = person_hash(x['manager'], key)
        out.append(x)
    return out


def pay_equity_pack(pack):
    """The pay equity and data quality checks of a people pack, refused if any would show a person."""
    checks = [c for c in pack['checks'] if c['pack'] in PACKS]
    bad = [c['id'] for c in checks if c['output_level'] == 'restricted' or c.get('evidence_sql')]
    if bad:
        raise SealedRunError(f'a sealed run releases aggregates only; these checks show people: {", ".join(bad)}')
    return {**pack, 'checks': checks}


def identifier_fields(fields):
    """Plan fields (table.column) that identify a person directly."""
    return sorted(f for f in fields if DIRECT_IDENTIFIERS.search(f.split('.', 1)[-1]))


# ---------- differencing ----------

def _cells(result):
    out = {}
    for d in result.get('detail', []):
        if 'n' in d:
            label = d.get('category') or d.get('measure') or d.get('field') or json.dumps(
                {k: v for k, v in d.items() if isinstance(v, str)}, sort_keys=True)
            out[label] = {k: d[k] for k in ('n', 'women', 'men') if isinstance(d.get(k), (int, float))}
    return out


def _params(chk):
    return json.dumps(chk.get('params', {}), sort_keys=True)


def guard(results, pack, ledger):
    """Apply the ledger to a new run's results. Returns (results, actions); raises on a parameter change."""
    actions = []
    params = {c['id']: _params(c) for c in pack['checks']}
    # category_gaps counts categories, not people; its people are guarded cell by cell below.
    by_cell = {c['id'] for c in pack['checks'] if c.get('builtin') == 'category_gaps'}
    for prior in ledger:
        changed = [cid for cid, p in params.items() if cid in prior['params'] and prior['params'][cid] != p]
        if changed:
            raise SealedRunError(f"refused: {', '.join(changed)} changed a parameter since released run {prior['run_id']}; "
                                 'a threshold change on the same people can expose a suppressed cell')
    for r in results:
        for prior in ledger:
            p = prior['checks'].get(r['id'])
            if not p:
                continue
            dp = abs((r.get('population') or 0) - (p['population'] or 0))
            if r['id'] not in by_cell and 0 < dp < MIN_COHORT and r.get('metric') is not None:
                r.update(metric=None, signed_metric=None, status='not_assessable', withheld=True, detail=[],
                         note=f"withheld: the population differs from released run {prior['run_id']} by fewer than "
                              f"{MIN_COHORT} people, so the two could be subtracted")
                actions.append({'check': r['id'], 'action': 'withheld', 'against': prior['run_id']})
                break
            keep = []
            for d in r.get('detail', []):
                cell = _cells({'detail': [d]})
                label, now = next(iter(cell.items())) if cell else (None, None)
                old = p['cells'].get(label) if label else None
                if old and any(0 < abs(now.get(k, 0) - old.get(k, 0)) < MIN_COHORT for k in ('n', 'women', 'men')):
                    r['suppressed_groups'] = r.get('suppressed_groups', 0) + 1
                    actions.append({'check': r['id'], 'action': 'merged', 'cell': label, 'against': prior['run_id']})
                    continue
                keep.append(d)
            r['detail'] = keep
    return results, actions


def ledger_path(root, name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,80}', name):
        raise SealedRunError(f'bad ledger name {name!r}')
    d = root / '_ledgers'
    d.mkdir(mode=0o700, exist_ok=True)
    return d / f'{name}.json'


def ledger_entry(run_id, pack, results):
    return {'run_id': run_id, 'params': {c['id']: _params(c) for c in pack['checks']},
            'checks': {r['id']: {'population': r.get('population'), 'cells': _cells(r)} for r in results}}


# ---------- the run ----------

def _shred(folder):
    for p in folder.rglob('*'):
        if p.is_file():
            with open(p, 'r+b') as f:
                f.write(b'\0' * p.stat().st_size)
    shutil.rmtree(folder, ignore_errors=True)


def run(pack, rows, as_of, key, store_root, ledger_name, run_id=None, log=None, now=None):
    """Seal, compute, release aggregates, purge. Returns (snapshot id, run record)."""
    log = log or (lambda line: print(line, file=sys.stderr))
    now = now or (lambda: dt.datetime.now(dt.timezone.utc))
    root = store.root(store_root)
    pack = pay_equity_pack(pack)
    run_id = run_id or f"{as_of}-{secrets.token_hex(4)}"
    lp = ledger_path(root, ledger_name)
    ledger = json.loads(lp.read_text()) if lp.exists() else []
    for stale in root.glob('sealed-*'):     # a row store left by a run that was killed part way
        _shred(stale)
        log(f'removed a row store left by an interrupted run ({stale.name})')
    sealed = seal(rows, key)
    del rows
    work = Path(tempfile.mkdtemp(prefix='sealed-', dir=root))
    os.chmod(work, 0o700)
    try:
        rows_file = work / 'rows.jsonl'
        with open(os.open(rows_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
            for r in sealed:
                f.write(json.dumps(r) + '\n')
        del sealed
        res = engine.run_pack(pack, [json.loads(line) for line in rows_file.read_text().splitlines()], as_of,
                              salt=secrets.token_hex(16))
    finally:
        _shred(work)
        purged_at = now().astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        present = work.exists()
    if present:
        raise SealedRunError(f'the row-level store {work.name} is still present after the purge')
    results = res['results']
    for r in results:
        for k in ('evidence', 'evidence_detail', 'evidence_count', 'annotations', 'beside'):
            r.pop(k, None)
        small = [d for d in r.get('detail', []) if 'n' in d and (d['n'] or 0) < MIN_COHORT]
        if small:
            raise SealedRunError(f"{r['id']}: a group under {MIN_COHORT} reached the output")
    results, actions = guard(results, pack, ledger)
    record = {'run_id': run_id, 'pack': 'pay_equity (sealed)', 'as_of': as_of, 'cohort_min': MIN_COHORT,
              'population': res['population'], 'checks': [r['id'] for r in results],
              'row_store': {'purged': True, 'present_after_purge': present, 'checked_at': purged_at},
              'differencing': {'against': [p['run_id'] for p in ledger], 'actions': actions},
              'person_key': 'held by the customer; not stored'}
    out = {'pack': res['pack'], 'as_of': as_of, 'population': res['population'], 'results': results}
    with tempfile.TemporaryDirectory(dir=root) as t:
        os.chmod(t, 0o700)
        (Path(t) / 'results.json').write_text(json.dumps(out, indent=1))
        (Path(t) / 'run_record.json').write_text(json.dumps(record, indent=1))
        sid = store.put(root, f'pay equity sealed {run_id}', [Path(t) / 'results.json', Path(t) / 'run_record.json'],
                        note='SEC-021 sealed run: aggregates only')['id']
    ledger.append(ledger_entry(run_id, pack, results))
    lp.write_text(json.dumps(ledger, indent=1))
    os.chmod(lp, 0o600)
    log(f"sealed run {run_id}: {len(results)} checks released, row store purged at {purged_at}, "
        f"{len(actions)} differencing action(s)")
    return sid, record


# ---------- DQ-02: who is missing gender ----------

def missing_gender(sealed_rows, viewer):
    """The consultant sees how many; only the customer's HR role gets the list, as person hashes it resolves itself."""
    gaps = [r['id'] for r in sealed_rows if not r.get('gender')]
    if viewer == 'consultant':
        return {'missing_gender': len(gaps), 'population': len(sealed_rows)}
    if viewer == 'customer_hr':
        return {'missing_gender': len(gaps), 'person_hashes': sorted(gaps)}
    raise SealedRunError(f'unknown viewer {viewer!r}: consultant (counts) or customer_hr (the list)')


def resolve(hashes, worker_ids, key):
    """Customer side: turn person hashes back into the customer's own worker ids with the key they hold."""
    back = {person_hash(w, _key(key)): w for w in worker_ids}
    return [back.get(h) for h in hashes]


# ---------- leak scan ----------

def row_values(rows, key=None):
    """Values that would show a row-level leak: worker ids, their hashes and each person's pay."""
    vals = set()
    for r in rows:
        vals.add(str(r['id']))
        if key:
            vals.add(person_hash(r['id'], key))
        pay = engine._num(r.get('base_pay'))
        if pay and pay >= 1000:
            vals |= {f'{pay:.2f}', repr(float(pay))} | ({str(int(pay))} if pay == int(pay) else set())
    return {v for v in vals if len(v) >= 5}


def scan_row_values(paths, rows, key=None):
    """[(file, value kind)] for every row-level value found in the given files and folders."""
    vals = row_values(rows, key)
    ids = {str(r['id']) for r in rows}
    hits = []
    for p in map(Path, paths):
        files = [p] if p.is_file() else [x for x in p.rglob('*') if x.is_file()] if p.is_dir() else []
        for f in files:
            text = f.read_bytes().decode('utf-8', 'replace')
            for v in vals:
                if re.search(rf'(?<![\w.]){re.escape(v)}(?![\w])', text):
                    hits.append((str(f), 'worker id' if v in ids else 'person hash' if re.fullmatch(r'[0-9a-f]{20}', v) else 'pay'))
    return hits


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run'])
    ap.add_argument('extract')
    ap.add_argument('as_of')
    ap.add_argument('--store', help='private store folder (default $WDMAP_SNAPSHOT_DIR)')
    ap.add_argument('--ledger', required=True)
    ap.add_argument('--pack', default=str(ROOT / 'assessment' / 'packs' / 'people.json'))
    a = ap.parse_args(argv)
    key = os.environ.get('WDMAP_PERSON_KEY', '')
    sid, record = run(json.load(open(a.pack)), engine.read_tsv(a.extract), a.as_of, key, a.store, a.ledger)
    print(f'filed snapshot {sid}; row store purged at {record["row_store"]["checked_at"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
