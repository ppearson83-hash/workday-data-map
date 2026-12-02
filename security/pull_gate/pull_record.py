#!/usr/bin/env python3
"""SEC-020: the signed pull record.

Every pull writes one record: who ran it, when, which tenant, and for each object read its source, the fields and
the row count. It holds no worker data: `check_no_worker_data` refuses any value that is not a name, a count or a
time. It is signed with HMAC-SHA256 under a key the customer generates and keeps (WDPULL_RECORD_KEY, supplied per
run and never stored by us), so the customer can verify it and nobody without the key can alter it: changing one row
count breaks the signature. Whoever holds the key during the run could re-sign, so when someone other than the
customer runs the pull, the customer keeps the key and runs the gate on their own machine (RUNBOOK.md).

    WDPULL_RECORD_KEY=... python3 security/pull_gate/pull_record.py verify pull_record.json
    python3 security/pull_gate/pull_record.py new-key          # prints a fresh random key for the customer to keep
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sys

VERSION = 1
NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_.:/-]{0,119}$')        # object, source and field names
LABEL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.,&()/:-]{0,119}$')  # who: role, organisation, integration user
RUN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$')                # run id
STAMP = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
HEX = re.compile(r'^[0-9a-f]{16,64}$')
TOP = {'version', 'status', 'run_id', 'who', 'started', 'finished', 'tenant', 'plan_sha256', 'notice_sha256', 'objects', 'key_id',
       'signature'}


def canonical(record):
    body = {k: v for k, v in record.items() if k != 'signature'}
    return json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def key_id(key):
    return hashlib.sha256(key).hexdigest()[:16]


def _key(key):
    if isinstance(key, str):
        key = key.encode()
    if not key or len(key) < 32:
        raise ValueError('the record key must be at least 32 bytes (pull_record.py new-key makes one)')
    return key


def sign(record, key, allowed_fields=None):
    """allowed_fields: the plan's `table.column` fields and tables; every recorded field must be one of them."""
    key = _key(key)
    rec = {**record, 'version': VERSION, 'key_id': key_id(key)}
    check_no_worker_data({**rec, 'signature': '0' * 64})
    if allowed_fields is not None:
        bad = sorted({f for o in rec['objects'] for f in o['fields']} - set(allowed_fields))
        if bad:
            raise ValueError(f'pull record refused: fields outside the plan {bad}')
    rec['signature'] = hmac.new(key, canonical(rec), hashlib.sha256).hexdigest()
    return rec


def verify(record, key):
    key = _key(key)
    try:
        check_no_worker_data(record)
    except (ValueError, TypeError, AttributeError):
        return False
    if record.get('key_id') != key_id(key):
        return False
    return hmac.compare_digest(record.get('signature', ''), hmac.new(key, canonical(record), hashlib.sha256).hexdigest())


def check_no_worker_data(r):
    """The record's shape, strictly: names, counts and times only, so no value read from the tenant can sit in it."""
    bad = []
    if r.get('version') != VERSION:
        bad.append('version')
    if r.get('status') not in ('complete', 'failed'):
        bad.append('status')
    if set(r) - TOP:
        bad.append(f'unexpected keys {sorted(set(r) - TOP)}')
    if not RUN.match(str(r.get('run_id', ''))):
        bad.append('run_id')
    for k in ('started', 'finished'):
        if not STAMP.match(str(r.get(k, ''))):
            bad.append(k)
    w = r.get('who') or {}
    if set(w) != {'role', 'organisation', 'integration_user'} or not all(isinstance(v, str) and LABEL.match(v) for v in w.values()):
        bad.append('who')
    t = r.get('tenant') or {}
    if set(t) != {'host', 'name'} or not re.match(r'^[a-z0-9.-]+$', str(t.get('host'))) or not NAME.match(str(t.get('name'))):
        bad.append('tenant')
    for k in ('plan_sha256', 'notice_sha256', 'key_id', 'signature'):
        if not HEX.match(str(r.get(k, ''))):
            bad.append(k)
    for i, o in enumerate(r.get('objects') or []):
        ok = (set(o) == {'object', 'source', 'fields', 'rows'} and NAME.match(str(o['object'])) and NAME.match(str(o['source']))
              and isinstance(o['fields'], list) and all(isinstance(f, str) and NAME.match(f) for f in o['fields'])
              and isinstance(o['rows'], int) and not isinstance(o['rows'], bool) and o['rows'] >= 0)
        if not ok:
            bad.append(f'objects[{i}]')
    if not isinstance(r.get('objects'), list):
        bad.append('objects')
    if bad:
        raise ValueError('pull record refused (names, counts and times only): ' + ', '.join(bad))


def main(argv):
    if argv[:1] == ['new-key']:
        print(secrets.token_hex(32))
        return 0
    if len(argv) != 2 or argv[0] != 'verify':
        print(__doc__)
        return 2
    key = os.environ.get('WDPULL_RECORD_KEY')
    if not key:
        print('set WDPULL_RECORD_KEY to the key you keep')
        return 2
    def no_dupes(pairs):
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError('duplicate key')
        return dict(pairs)
    try:
        rec = json.load(open(argv[1]), object_pairs_hook=no_dupes)
        ok = isinstance(rec, dict) and verify(rec, key)
    except ValueError:
        ok = False
    print('verified' if ok else 'NOT VERIFIED: the record was changed or signed with another key')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
