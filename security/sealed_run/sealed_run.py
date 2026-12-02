#!/usr/bin/env python3
"""SEC-021: run the pay equity pack as a sealed job.

Pay equity needs gender, rating and pay per person, so the rule that keeps special-category data away from the
tooling (SEC-010) cannot apply to it. This is the narrow exception, in two halves:

**Customer side** (`seal-extract`, run by the customer with a key only they hold):
- keeps only the columns the sealed checks need (SEALED_COLUMNS, an allow-list; no name, e-mail, date of birth or
  employee id) and replaces the worker id with an HMAC-SHA256 under the customer's person key;
- writes, for the customer's HR role only, the named list of workers missing gender (DQ-02). It never leaves them.

**Our side** (`run`, which never sees the key or a raw id):
1. Takes the sealed extract from the store's inbox (`<store>/_inbox/`, a private folder outside any repository) and
   refuses it if any id is not a person hash or any column is outside the allow-list.
2. Runs only the reviewed pay equity checks (pinned by hash to assessment/packs/people.json), keeps the rows in
   memory, then overwrites, syncs and deletes the extract, checks that it is gone, and writes the result and the
   time of that check to the run record, on success and on failure alike.
3. Releases aggregates only: no per-person evidence, every group of at least MIN_COHORT, and pay quartiles only when
   each quartile holds at least MIN_COHORT people.
4. Blocks differencing with one ledger per store (one store per customer), written atomically under a lock before
   anything is filed, and cross-checked against the filed snapshots so a deleted or reset ledger refuses the run. It
   holds, per released run, each check's definition hash and, for each population and cell, the counts of people,
   women and men and a 16-bit digest of who is in it (too short to identify anyone). On a rerun:
   - a check whose definition changed, or that is new, is refused;
   - a population whose counts differ by fewer than MIN_COHORT, or whose members changed at equal counts, has its
     population-level checks withheld (only id, title and a note are kept);
   - a cell that changed the same way is merged into the suppressed count, and the check's metric is recomputed from
     the cells left.

    python3 security/sealed_run/sealed_run.py seal-extract raw.tsv sealed.tsv hr_missing_gender.tsv   # customer, with WDMAP_PERSON_KEY
    python3 security/sealed_run/sealed_run.py run sealed.tsv 2026-12-01 --store DIR                    # us, no key
"""
import argparse
import contextlib
import csv
import io
import datetime as dt
import fcntl
import hashlib
import hmac
import importlib.util
import json
import os
import re
import secrets
import shutil
import stat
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
PACK_FILE = ROOT / 'assessment' / 'packs' / 'people.json'
SEALED_CHECKS = ('ASM-PE-01', 'ASM-PE-02', 'ASM-PE-03', 'ASM-DQ-01')
# The only columns a sealed extract may hold, and the catalog field each comes from (the SEC-010 exception lists
# exactly these; a test compares the two).
SEALED_COLUMNS = {
    'id': 'person hash (HMAC-SHA256 of the worker id under the customer\'s key)',
    'gender': 'worker.gender',
    'base_pay': 'position.total_base_pay_annualized_amount',
    'fte': 'position.fte',
    'grade': 'position.compensation_grade',
    'grade_profile': 'position.compensation_grade_profile',
    'mlevel': 'position.management_level',
    'location': 'position.location',
    'rating': 'worker.rating_most_recent',            # sent as 1 when present, blank when missing (DQ-02 only)
    'compa_ratio': 'position.compa_ratio',            # likewise
}
PRESENCE_ONLY = ('rating', 'compa_ratio')
TENANT_LABEL = 'wdmap sealed pay equity tenant'
HASH = re.compile(r'^[0-9a-f]{20}$')
# Words that name or identify a person directly. Checked case-insensitively on every field, whole table column and
# unplaced item of the pay equity and DQ-02 plans.
DIRECT_IDENTIFIERS = re.compile(
    r'(^|[^a-z])(legal[ _-]?name|preferred[ _-]?name|first[ _-]?name|last[ _-]?name|full[ _-]?name|family[ _-]?name|'
    r'given[ _-]?name|name|e[ _-]?mail|email[ _-]?address|date[ _-]?of[ _-]?birth|birth[ _-]?date|birthdate|dob|'
    r'employee[ _-]?(id|number)|worker[ _-]?(id|number)|workday[ _-]?id|national[ _-]?id(entifier)?|social[ _-]?security|'
    r'ssn|passport|phone|mobile|home[ _-]?address|user[ _-]?name|username)([^a-z]|$)', re.I)


class SealedRunError(Exception):
    pass


def person_hash(value, key):
    return hmac.new(key.encode(), str(value).encode(), hashlib.sha256).hexdigest()[:20]


def identifier_fields(items):
    """Fields, columns or items that identify a person directly."""
    return sorted(i for i in items if DIRECT_IDENTIFIERS.search(str(i).split('.', 1)[-1]))


# ---------- customer side ----------

def _key(key):
    if not key or len(key) < 32:
        raise SealedRunError('the person key (WDMAP_PERSON_KEY) must be at least 32 characters, made and kept by the customer')
    return key


def seal(rows, key):
    """Customer side: allow-listed columns only, the worker id replaced by the customer's keyed hash."""
    key = _key(key)
    out = []
    for r in rows:
        if not r.get('id'):
            raise SealedRunError('every row needs an id to hash')
        x = {k: r.get(k) for k in SEALED_COLUMNS if k != 'id'}
        for k in PRESENCE_ONLY:
            x[k] = 1 if r.get(k) not in (None, '') else None
        x['id'] = person_hash(r['id'], key)
        out.append(x)
    return out


def tenant_fingerprint(key):
    """Customer side: one value per customer key, so every sealed extract names the ledger it belongs to."""
    return person_hash(TENANT_LABEL, _key(key))


def hr_missing_gender(rows):
    """Customer side, for the customer's HR role only: the workers with no gender, by their own ids."""
    return sorted(str(r['id']) for r in rows if not r.get('gender'))


def resolve(hashes, worker_ids, key):
    """Customer side: turn person hashes back into the customer's own worker ids with the key they hold."""
    back = {person_hash(w, _key(key)): w for w in worker_ids}
    return [back.get(h) for h in hashes]


def write_tsv(path, rows, columns):
    with open(path, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=columns, delimiter='\t', extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow({k: '' if r.get(k) is None else r.get(k) for k in columns})


# ---------- our side: the pinned pack ----------

FIGURE_FIELDS = ('id', 'pack', 'output_level', 'builtin', 'params', 'metric_sql', 'detail_sql', 'evidence_sql',
                 'beside_sql', 'attribute_fields')


def _definition(chk):
    """Hash of what changes a figure (wording edits do not count), with the engine's version of the builtin."""
    body = {k: chk.get(k) for k in FIGURE_FIELDS}
    body['engine'] = _engine_version()
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def _engine_version():
    """Every line of the engine can change a figure (normalise, derive, suppression, the builtins), so its whole
    source is part of each definition: an engine change is a changed check and starts a new reporting cycle."""
    return hashlib.sha256(Path(engine.__file__).read_bytes()).hexdigest()[:16]


def reviewed_pack():
    pack = json.loads(PACK_FILE.read_text())
    return {**pack, 'checks': [c for c in pack['checks'] if c['id'] in SEALED_CHECKS]}


def check_pack(pack):
    want = {c['id']: _definition(c) for c in reviewed_pack()['checks']}
    got = {c['id']: _definition(c) for c in pack['checks']}
    if got != want:
        raise SealedRunError('the sealed run uses the reviewed pay equity checks only (assessment/packs/people.json); '
                             f'differs: {", ".join(sorted(set(got) ^ set(want) | {k for k in got if got[k] != want.get(k)}))}')
    bad = [c['id'] for c in pack['checks'] if c['output_level'] == 'restricted' or c.get('evidence_sql')]
    if bad:
        raise SealedRunError(f'a sealed run releases aggregates only; these checks show people: {", ".join(bad)}')
    return pack


def read_extract(path):
    """A sealed extract on disk (customer-side checks; the run itself reads through one descriptor, parse_extract)."""
    return parse_extract(Path(path).read_text())


def parse_extract(text):
    """The sealed extract's text: the header must be exactly SEALED_COLUMNS. Messages never quote it, as its first line
    may be a data row. It only ever parses the text it is given: it never opens a file."""
    if True:
        rd = csv.reader(io.StringIO(text, newline=''), delimiter='\t')
        header = next(rd, None)
        if header != list(SEALED_COLUMNS):
            raise SealedRunError(f'the sealed extract header must be exactly: {", ".join(SEALED_COLUMNS)}')
        rows = []
        for line in rd:
            if len(line) != len(header):
                raise SealedRunError('a row of the sealed extract has the wrong number of fields')
            rows.append(dict(zip(header, line)))
    return check_extract(rows)


def check_extract(rows):
    if any(set(r) - set(SEALED_COLUMNS) for r in rows):
        raise SealedRunError('the sealed extract holds columns outside the allow-list')
    ids = [str(r.get('id', '')) for r in rows]
    if not all(HASH.match(i) for i in ids):
        raise SealedRunError('every id in a sealed extract must be a person hash: seal it on the customer side first')
    if len(set(ids)) != len(ids):
        raise SealedRunError('the sealed extract repeats a person')
    if any(r.get(k) not in (None, '', '1', 1) for r in rows for k in PRESENCE_ONLY):
        raise SealedRunError(f'{" and ".join(PRESENCE_ONLY)} are sent as presence flags (1 or blank), not values')
    return [{k: r.get(k) for k in SEALED_COLUMNS} for r in rows]


# ---------- differencing ----------

def _digest(hashes):
    """16 bits over who is in a group: tells a change of members at equal counts, too short to identify anyone."""
    x = 0
    for h in hashes:
        x ^= int(hashlib.sha256(h.encode()).hexdigest()[:4], 16)
    return f'{x:04x}'


def _counts(rows):
    """Counts and a digest of the people, of the women and of the men: a swap inside one gender is seen even when
    other joiners hide it in the totals."""
    w = [r for r in rows if r['gender'] == 'F']
    m = [r for r in rows if r['gender'] == 'M']
    return {'n': len(rows), 'women': len(w), 'men': len(m), 'digest': _digest(r['id'] for r in rows),
            'women_digest': _digest(r['id'] for r in w), 'men_digest': _digest(r['id'] for r in m)}


def _people(rows):
    return _counts([r for r in rows if r['gender'] in ('F', 'M') and (r['pay_fte'] or 0) > 0])


def _all(rows):
    return _counts(rows)


def groups(rows, pack):
    """Per check: the population it ran on, and per category cell, counts and digest (computed by us, not the engine)."""
    out = {}
    for c in pack['checks']:
        g = {'population': _all(rows) if c['pack'] == 'data_quality' else _people(rows), 'cells': {}}
        if c.get('builtin') == 'category_gaps':
            by = c['params']['category']
            cells = {}
            for r in rows:
                if r['gender'] in ('F', 'M') and (r['pay_fte'] or 0) > 0:
                    cells.setdefault(' / '.join(str(r[k]) for k in by), []).append(r)
            # Only cells the engine can release (MIN_COHORT women and men) are kept; a smaller one never reaches the
            # ledger. The set of labels is kept as one hash, so a relabelled category is noticed.
            g['cells'] = {k: _people(v) for k, v in cells.items()
                          if min(sum(r['gender'] == 'F' for r in v), sum(r['gender'] == 'M' for r in v)) >= MIN_COHORT}
            g['labels'] = hashlib.sha256('\n'.join(sorted(cells)).encode()).hexdigest()[:16]
        out[c['id']] = g
    return out


def _moved(a, b):
    """True when subtracting b from a could isolate fewer than MIN_COHORT people: for all people, the women and the
    men, a count that moved by 1 to 4, or the same count with different people."""
    for count, digest in (('n', 'digest'), ('women', 'women_digest'), ('men', 'men_digest')):
        d = abs(a[count] - b[count])
        if 0 < d < MIN_COHORT or (d == 0 and a.get(digest) != b.get(digest)):
            return True
    return False


def _share(d):
    for k in ('value', 'share', 'metric'):
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v if v <= 1 else v / 100
    return None


def _withhold(r, note):
    keep = {k: r[k] for k in ('id', 'pack', 'title', 'catalogue_ref', 'output_level', 'basis', 'question', 'why_it_matters',
                              'fix_hint', 'green_max', 'amber_max', 'unit') if k in r}
    return {**keep, 'status': 'not_assessable', 'metric': None, 'detail': [], 'withheld': True, 'note': note}


def guard(results, pack, now_groups, ledger):
    """Apply the ledger to a new run. Returns (results, actions); raises when a check is new or changed."""
    defs = {c['id']: _definition(c) for c in pack['checks']}
    for prior in ledger:
        changed = [cid for cid, d in defs.items() if prior['definitions'].get(cid) != d]
        if changed or prior.get('cohort_min') != MIN_COHORT:
            raise SealedRunError(f"refused: {', '.join(changed) or 'the cohort minimum'} differs from released run "
                                 f"{prior['run_id']}; a changed or new check on the same people can expose a suppressed cell")
    chk = {c['id']: c for c in pack['checks']}
    actions, out = [], []
    for r in results:
        g = now_groups[r['id']]
        prior = next((p for p in ledger if _moved(g['population'], p['groups'][r['id']]['population'])), None)
        if prior and chk[r['id']].get('builtin') != 'category_gaps':
            out.append(_withhold(r, f"withheld: the people differ from released run {prior['run_id']} by fewer than "
                                    f"{MIN_COHORT}, so the two could be subtracted"))
            actions.append({'check': r['id'], 'action': 'withheld', 'against': prior['run_id']})
            continue
        if chk[r['id']].get('builtin') == 'category_gaps':
            relabelled = next((p for p in ledger if p['groups'][r['id']].get('labels') != g.get('labels')), None)
            if relabelled:
                out.append(_withhold(r, f"withheld: the categories differ from released run {relabelled['run_id']}, so "
                                        'cells could be matched across the two and subtracted'))
                actions.append({'check': r['id'], 'action': 'withheld', 'against': relabelled['run_id']})
                continue
            merged = set()
            for label, now in g['cells'].items():
                for p in ledger:
                    old = p['groups'][r['id']]['cells'].get(label)
                    if old and _moved(now, old):
                        merged.add(label)
                        actions.append({'check': r['id'], 'action': 'merged', 'cell': label, 'against': p['run_id']})
                        break
            if merged:
                shown = [d for d in r['detail'] if d.get('category') not in merged]
                hidden = sum(1 for d in r['detail'] if d.get('category') in merged)
                flagged = sum(1 for d in shown if d.get('at_or_over_trigger'))
                metric = flagged if shown else None
                r = {**r, 'detail': shown, 'metric': metric, 'population': len(shown),
                     'status': engine._status(metric, chk[r['id']]),
                     'suppressed_groups': r.get('suppressed_groups', 0) + hidden}
        out.append(r)
    return out, actions


# ---------- the store: inbox, ledger, lock ----------

@contextlib.contextmanager
def locked(root):
    with open(root / '.sealed.lock', 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _ledger_file(root):
    d = root / '_ledgers'
    d.mkdir(mode=0o700, exist_ok=True)
    return d / 'pay_equity_sealed.json'


def _released(root):
    out = set()
    for d in root.iterdir():
        rec = d / 'run_record.json'
        if d.is_dir() and rec.exists():
            j = json.loads(rec.read_text())
            if j.get('pack') == 'pay_equity (sealed)' and j.get('status') == 'released':
                out.add(j['run_id'])
    return out


def registry_file():
    return Path(os.environ.get('WDMAP_SEALED_REGISTRY') or Path.home() / '.wdmap' / 'sealed_stores.json')


@contextlib.contextmanager
def _registry():
    f = registry_file()
    f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(f.with_suffix('.lock'), 'a') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        reg = json.loads(f.read_text()) if f.exists() else {}
        yield reg
        tmp = f.with_suffix('.tmp')
        tmp.write_text(json.dumps(reg, indent=1))
        os.chmod(tmp, 0o600)
        os.replace(tmp, f)


def register(tenant, store_root, rotate_from=None, now=None):
    """Onboarding, done once per customer: bind their tenant fingerprint to one store. A run only accepts a registered
    fingerprint, so a made-up fingerprint (or a fresh store) cannot start an empty ledger. After the customer rotates
    their key, register the new fingerprint with rotate_from=the old one: it joins the same store and ledger."""
    if not HASH.match(tenant or '') or (rotate_from and not HASH.match(rotate_from)):
        raise SealedRunError('a tenant fingerprint is 20 hex characters (seal-extract writes it to <extract>.tenant)')
    here = str(store.root(store_root).resolve())
    stamp = _stamp(now or (lambda: dt.datetime.now(dt.timezone.utc)))
    with _registry() as reg:
        if tenant in reg:
            if reg[tenant]['store'] != here:
                raise SealedRunError('refused: this customer is registered to another store; run there, so its ledger applies')
            return reg[tenant]
        if rotate_from:
            if reg.get(rotate_from, {}).get('store') != here:
                raise SealedRunError('refused: the old fingerprint is not registered to this store')
        elif any(e['store'] == here for e in reg.values()):
            raise SealedRunError('refused: this store belongs to another customer (for a rotated key, pass the old fingerprint)')
        reg[tenant] = {'store': here, 'registered_at': stamp, 'rotated_from': rotate_from}
        return reg[tenant]


def check_registered(tenant, root):
    """The fingerprints this store's ledger may hold: the tenant's own and those it was rotated from."""
    here = str(Path(root).resolve())
    with _registry() as reg:
        entry = reg.get(tenant)
        if not entry:
            raise SealedRunError('refused: this customer is not registered (onboarding runs register-customer once)')
        if entry['store'] != here:
            raise SealedRunError('refused: this customer is registered to another store; run there, so its ledger applies')
        return {t for t, e in reg.items() if e['store'] == here}


def read_ledger(root, tenants=None):
    f = _ledger_file(root)
    ledger = json.loads(f.read_text()) if f.exists() else []
    if tenants and any(e.get('tenant') not in tenants for e in ledger):
        raise SealedRunError('refused: this store\'s ledger belongs to another customer')
    missing = _released(root) - {e['run_id'] for e in ledger}
    if missing:
        raise SealedRunError(f"refused: released run(s) {', '.join(sorted(missing))} are not in the ledger, which was "
                             'deleted or reset; restore it before running again')
    return ledger


def write_ledger(root, ledger):
    f = _ledger_file(root)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix='.ledger-')
    with os.fdopen(fd, 'w') as out:
        json.dump(ledger, out, indent=1)
        out.flush()
        os.fsync(out.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def inbox(root):
    d = root / '_inbox'
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def _open(path):
    """Open a delivered file once: no symlink, a regular file, one link. Reads and the shred use this descriptor."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    except OSError as e:
        if os.path.islink(path):
            raise SealedRunError('deliver the file itself, not a link') from None
        raise SealedRunError(f'a delivered file could not be opened ({type(e).__name__})') from None
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        os.close(fd)
        raise SealedRunError('a delivered file must be a plain file with one link')
    return fd


def _read(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while chunk := os.read(fd, 1 << 20):
        chunks.append(chunk)
    return b''.join(chunks).decode('utf-8')


def _shred(path, fd=None):
    """Overwrite (through fd when given), sync and unlink. Returns (overwritten, gone)."""
    overwritten = False
    with contextlib.suppress(OSError, SealedRunError):
        fd = fd if fd is not None else _open(path)
    if fd is not None:
        with contextlib.suppress(OSError):
            size = os.fstat(fd).st_size
            os.lseek(fd, 0, os.SEEK_SET)
            left = size
            while left > 0:
                left -= os.write(fd, b'\0' * min(left, 1 << 20))
            os.fsync(fd)
            overwritten = True
        with contextlib.suppress(OSError):
            os.close(fd)
    with contextlib.suppress(OSError):
        os.unlink(path)
    return overwritten, not os.path.lexists(path)


def _stamp(now):
    return now().astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _file(root, run_id, files):
    with tempfile.TemporaryDirectory(dir=root) as t:
        os.chmod(t, 0o700)
        paths = []
        for name, body in files.items():
            (Path(t) / name).write_text(json.dumps(body, indent=1))
            paths.append(Path(t) / name)
        return store.put(root, f'pay equity sealed {run_id}', paths, note='SEC-021 sealed run: aggregates only')['id']


# ---------- the run ----------

def run(extract, as_of, store_root=None, run_id=None, log=None, now=None, pack=None):
    """Run the sealed pack on a sealed extract in the store's inbox. Returns (snapshot id, run record).
    The extract is destroyed whatever happens once it is in this store's inbox, and a run record (released, refused or
    failed) is filed for every run that reaches the lock and is not interrupted (Ctrl-C or SIGTERM)."""
    log = log or (lambda line: print(line, file=sys.stderr))
    now = now or (lambda: dt.datetime.now(dt.timezone.utc))
    extract = Path(os.path.abspath(extract))
    tenant_file = extract.with_name(extract.name + '.tenant')
    try:
        root = store.root(store_root)
        box = Path(os.path.abspath(inbox(root)))
    except Exception as e:
        raise SealedRunError(f'the store could not be opened ({type(e).__name__})') from None
    if box.is_symlink() or extract.parent != box or box.resolve() != box:
        # Not this store's inbox: refuse without touching the file, which may be another store's delivery.
        raise SealedRunError(f'put the sealed extract itself (not a link) in {box} first: the run destroys it when it ends')
    good_id = bool(run_id is None or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,60}', run_id))
    run_id = run_id if run_id and good_id else f"{as_of if re.fullmatch(r'[0-9-]{1,20}', str(as_of)) else 'run'}-{secrets.token_hex(4)}"
    record = {'run_id': run_id, 'pack': 'pay_equity (sealed)', 'as_of': as_of, 'cohort_min': MIN_COHORT,
              'person_key': 'held by the customer; never supplied to this run', 'registry': str(registry_file())}
    fds = {'tenant': None, 'extract': None}
    shredded = None
    try:
        with locked(root):
            error = None
            try:
                if not good_id:
                    raise SealedRunError('bad run id')
                fds['tenant'] = _open(tenant_file) if os.path.lexists(tenant_file) else None
                fds['extract'] = _open(extract)
                pack = check_pack(pack or reviewed_pack())
                tenant = _read(fds['tenant']).strip() if fds['tenant'] is not None else ''
                if not HASH.match(tenant):
                    raise SealedRunError('the extract comes without its tenant fingerprint (seal-extract writes <extract>.tenant)')
                tenants = check_registered(tenant, root)
                ledger = read_ledger(root, tenants)
                rows = parse_extract(_read(fds['extract']))
            except SealedRunError as e:
                error = e
            except Exception as e:  # never echo the engine's message: it can carry a person hash
                error = SealedRunError(f'the extract could not be read ({type(e).__name__})')
            finally:
                _shred(tenant_file, fds['tenant'])
                shredded = _shred(extract, fds['extract'])
            overwritten, gone = shredded
            record['extract'] = {'destroyed': gone and overwritten, 'overwritten': overwritten, 'present_after': not gone,
                                 'checked_at': _stamp(now)}
            if error is None and not (gone and overwritten):
                error = SealedRunError('the sealed extract was not overwritten and removed')
            if error is not None:
                record.update(status='refused', reason=str(error))
                _file(root, run_id, {'run_record.json': record})
                log(f'sealed run {run_id} refused; extract destroyed: {gone and overwritten}')
                raise error
            try:
                res = engine.run_pack(pack, rows, as_of, salt=secrets.token_hex(16))
                derived = engine.derive(engine.normalise(rows))
                del rows
                now_groups = groups(derived, pack)
                _all_now = _all(derived)
                del derived
                results = res['results']
                for r in results:
                    for k in ('evidence', 'evidence_detail', 'evidence_count', 'annotations', 'beside', 'attribution_rows'):
                        r.pop(k, None)
                    if any('n' in d and (d['n'] or 0) < MIN_COHORT for d in r.get('detail', [])):
                        raise SealedRunError(f"{r['id']}: a group under {MIN_COHORT} reached the output")
                    quart = [d for d in r.get('detail', []) if str(d.get('measure', '')).startswith('women in')]
                    if quart and ((r.get('population') or 0) < 4 * MIN_COHORT or  # each pay quartile needs MIN_COHORT people
                                  any(_share(d) in (0, 1) for d in quart)):     # an all-women or all-men band names everyone's gender
                        r['detail'] = [d for d in r['detail'] if not str(d.get('measure', '')).startswith('women in')]
                        r['note'] = 'pay quartiles not shown'
                results, actions = guard(results, pack, now_groups, ledger)
            except SealedRunError as e:
                record.update(status='failed', reason=str(e))
                _file(root, run_id, {'run_record.json': record})
                raise
            except Exception as e:
                record.update(status='failed', reason=f'the engine stopped ({type(e).__name__})')
                _file(root, run_id, {'run_record.json': record})
                raise SealedRunError(record['reason']) from None
            moved = next((p for p in ledger if 'all' in p and _moved(_all_now, p['all'])), None)
            population = None if moved else res['population']
            if moved:  # the benchmark's size note and fit are worded from the head count
                for r in results:
                    if isinstance(r.get('benchmark'), dict):
                        r['benchmark'] = {k: v for k, v in r['benchmark'].items() if k not in ('size_note', 'size_fit')}
            record.update(status='released', population=population, checks=[r['id'] for r in results],
                          differencing={'against': [p['run_id'] for p in ledger], 'actions': actions})
            # The ledger entry goes first: an entry with no snapshot only makes later runs stricter.
            ledger.append({'run_id': run_id, 'tenant': tenant, 'cohort_min': MIN_COHORT,
                           'definitions': {c['id']: _definition(c) for c in pack['checks']}, 'groups': now_groups, 'all': _all_now})
            write_ledger(root, ledger)
            sid = _file(root, run_id, {'results.json': {'pack': res['pack'], 'as_of': as_of, 'population': population if population is not None else 'not shown', 'results': results},
                                       'run_record.json': record})
    finally:
        if shredded is None:    # interrupted before the shred (waiting for the lock): destroy by name
            for path in (tenant_file, extract):
                if os.path.lexists(path) and not os.path.islink(path):
                    _shred(path)
    log(f"sealed run {run_id}: {len(results)} checks released, extract destroyed at {record['extract']['checked_at']}, "
        f"{len(actions)} differencing action(s)")
    return sid, record


# ---------- leak scan ----------

def row_values(rows, key=None):
    """Values that would show a row-level leak: worker ids, their hashes, each person's pay and pay per FTE."""
    vals = set()
    for r in rows:
        vals.add(str(r['id']))
        if key:
            vals.add(person_hash(r['id'], key))
        pay, fte = engine._num(r.get('base_pay')), engine._num(r.get('fte'))
        for v in {pay, pay / fte if pay and fte else None} - {None}:
            if v >= 1000:
                vals |= {f'{v:.2f}', repr(float(v)), f'{v:,.2f}', f'{v:,.0f}'} | ({str(int(v))} if v == int(v) else set())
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
                if re.search(rf'(?<![\w.,]){re.escape(v)}(?![\w]|[.,]\d)', text):
                    hits.append((str(f), 'worker id' if v in ids else 'person hash' if HASH.match(v) else 'pay'))
    return hits


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('seal-extract', help='customer side: seal a raw extract with WDMAP_PERSON_KEY')
    s.add_argument('raw')
    s.add_argument('sealed')
    s.add_argument('hr_list', help="the named list of workers missing gender, for the customer's HR role only")
    r = sub.add_parser('run', help='our side: run the sealed pack on a sealed extract in the store inbox')
    r.add_argument('extract')
    r.add_argument('as_of')
    r.add_argument('--store', help='private store folder (default $WDMAP_SNAPSHOT_DIR)')
    g = sub.add_parser('register-customer', help='onboarding, once: bind a customer\'s tenant fingerprint to a store')
    g.add_argument('fingerprint')
    g.add_argument('--store', help='private store folder (default $WDMAP_SNAPSHOT_DIR)')
    g.add_argument('--rotated-from', help='the old fingerprint, after the customer rotated their key')
    a = ap.parse_args(argv)
    if a.cmd == 'register-customer':
        e = register(a.fingerprint, a.store, a.rotated_from)
        print(f"registered to {e['store']} at {e['registered_at']}")
        return 0
    if a.cmd == 'seal-extract':
        raw = engine.read_tsv(a.raw)
        key = os.environ.get('WDMAP_PERSON_KEY', '')
        write_tsv(a.sealed, seal(raw, key), list(SEALED_COLUMNS))
        Path(a.sealed + '.tenant').write_text(tenant_fingerprint(key) + '\n')
        Path(a.hr_list).write_text('worker_id\n' + ''.join(f'{w}\n' for w in hr_missing_gender(raw)))
        print(f'sealed {len(raw)} rows; send {a.sealed} with {a.sealed}.tenant. {len(hr_missing_gender(raw))} missing gender are listed for HR in {a.hr_list}')
        return 0
    if os.environ.get('WDMAP_PERSON_KEY'):
        print('refused: the person key is the customer\'s; unset WDMAP_PERSON_KEY before a sealed run', file=sys.stderr)
        return 2
    sid, record = run(a.extract, a.as_of, a.store)
    print(f'filed snapshot {sid}; extract destroyed at {record["extract"]["checked_at"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
