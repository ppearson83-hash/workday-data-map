"""True deltas for report-pull integrations (INT-005).

A RaaS extract is a full picture every run. With a state folder the host keeps a snapshot of the last delivered run
and sends only what changed: workers new since then (adds), workers whose rendered record differs (changes), and one
leaver record for each worker who was delivered last time and is gone now. The spec says how:

    delta:
      key: external_id                 # the detail field that names one record across runs
      leaver:                          # the record sent for a key that has gone from the extract
        keep: [external_id, user_name] # fields sent with the values delivered last time
        set: {active: "false"}         # fields sent with these values; every other field is blank

The snapshot is <state>/<integration>.json: per key, the SHA-256 of the record as last rendered and the values of
the leaver's `keep` fields only. It is written after a delivery succeeds, so a failed delivery is sent again next run.
It is worker data, so the state folder must be outside any git checkout (so never in this repository, its public site
or a customer's checked-out repository): engine/host/README.md names where it lives on each host.
"""
import datetime, hashlib, json, os, tempfile
from . import runtime

FORMAT = 1
OVERRIDE = runtime.OVERRIDE   # an entry carrying final field values (a leaver), read by runtime.field_value


class DeltaError(Exception):
    """A refusal with fixed wording, safe for a public run log."""


def config(spec, mapping):
    d = spec.get('delta')
    if not d:
        raise DeltaError('the spec has no delta block: a delta run needs delta.key and delta.leaver')
    _, det, _ = runtime.layout(spec)
    ids = {r['field_id'] for r in runtime.record_rows(mapping, det['id'])}
    lv = d.get('leaver') or {}
    keep, setv = list(lv.get('keep') or []), dict(lv.get('set') or {})
    for f in [d.get('key'), *keep, *setv]:
        if f not in ids:
            raise DeltaError('the spec delta block names a field that is not in the detail record')
    if d['key'] not in keep:
        keep.insert(0, d['key'])   # a leaver must say who left
    # the leaver must pass the supplier spec: every mandatory field read from the extract is kept or set
    rows = runtime.record_rows(mapping, det['id'])
    if any(r['required'] == 'M' and r['source']['kind'] == 'workday' and r['field_id'] not in keep and r['field_id'] not in setv
           for r in rows):
        raise DeltaError('the spec delta.leaver leaves a mandatory field blank: add it to keep or set')
    fields = {f['id']: f for f in det['fields']}
    for f, v in setv.items():
        codes = [str(a.get('code')) for a in fields.get(f, {}).get('allowed') or []]
        if codes and str(v) not in codes:
            raise DeltaError('the spec delta.leaver sets a field to a value its allowed codes do not hold')
    return {'key': d['key'], 'keep': keep, 'set': {k: str(v) for k, v in setv.items()}}


def in_git_checkout(path):
    d = os.path.realpath(path)
    while True:
        if os.path.lexists(os.path.join(d, '.git')):
            return True
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up


def state_file(state_dir, integration):
    repo = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
    real = os.path.realpath(state_dir)
    if real == repo or real.startswith(repo + os.sep) or in_git_checkout(state_dir):
        raise DeltaError('the state folder is inside a git checkout (this repository, its public site or a checked-out '
                         'repo): snapshots hold worker data, keep them where engine/host/README.md says')
    return os.path.join(state_dir, integration + '.json')


def load(path, spec_id, key, keep=None):
    if not os.path.exists(path):
        return None
    snap = json.load(open(path))
    if snap.get('format') != FORMAT or snap.get('spec_id') != spec_id or snap.get('key') != key \
            or (keep is not None and snap.get('keep') != keep):
        raise DeltaError('the snapshot was made for another spec or key: move it aside to start again with a full send')
    return snap


def _h(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode('utf-8')).hexdigest()


def plan(spec, mapping, entries, params, snap, max_leaver_share=0.5, allow_mass_leavers=False):
    """(entries to send, the snapshot to keep once they are delivered, counts). With no snapshot every entry is an add
    and nobody is a leaver."""
    cfg = config(spec, mapping)
    _, det, _ = runtime.layout(spec)
    rows = runtime.record_rows(mapping, det['id'])
    before = (snap or {}).get('records', {})
    now, send, counts = {}, [], {'adds': 0, 'changes': 0, 'unchanged': 0, 'leavers': 0}
    for e in entries:
        vals = {r['field_id']: runtime.field_value(r, e, params) for r in rows}
        k = vals[cfg['key']]
        if k == '':
            raise DeltaError('a record has a blank delta key: the extract cannot be compared with the last run')
        if k in now:
            raise DeltaError('two records share a delta key: the extract cannot be compared with the last run')
        h = _h([vals[r['field_id']] for r in rows])
        now[k] = {'h': h, 'keep': {f: vals[f] for f in cfg['keep']}}
        old = before.get(k)
        if old is None:
            counts['adds'] += 1
            send.append(e)
        elif old['h'] != h:
            counts['changes'] += 1
            send.append(e)
        else:
            counts['unchanged'] += 1
    gone = sorted(set(before) - set(now))
    # a short extract would deprovision everyone; a handful of leavers in a small population is normal
    if before and not allow_mass_leavers and len(gone) > max(2, max_leaver_share * len(before)):
        raise DeltaError(f'{len(gone)} of {len(before)} records would be sent as leavers: refused as a likely short '
                         'extract; check the report, or rerun with --allow-mass-leavers')
    for k in gone:
        send.append({OVERRIDE: {**before[k]['keep'], **cfg['set']}})
        counts['leavers'] += 1
    keep = {'format': FORMAT, 'spec_id': spec['spec_id'], 'key': cfg['key'], 'keep': cfg['keep'],
            'saved': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'records': now}
    return send, keep, counts


def check_writable(path):
    """Before anything is delivered: the snapshot can be written, so a delivered file is always remembered."""
    d = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix='.probe-')
        os.close(fd)
        os.unlink(tmp)
    except OSError:
        raise DeltaError('the state folder cannot be written: nothing was delivered')


def save(path, snap):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix='.snapshot-', suffix='.part')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(snap, f, sort_keys=True)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
