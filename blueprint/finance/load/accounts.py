"""INT-023: load the chart of accounts from a staging run into the blueprint ledger (finance.ledger_account).

The same staged copy feeds the Business Central setup (node migrate/cli.mjs setup --from-run <run>); both write the
shared reconciliation report (staging/reconciliation.py), so their source counts can be compared line for line.

    python3 blueprint/finance/load/accounts.py --run <staging run> --out <report dir> [--apply] [psql args...]

  1. Checks the run is where it may be (a tenant run only in the private store, staging/location.py), the manifest
     (contract version 1) and the staged file's rows and sha256.
  2. Matches each staged account to the ledger by its code. A new code is created; the same name and type is
     unchanged; a new name is updated; a different account type is rejected (a ledger never changes an account's
     type under its postings), as are a duplicate code or a type the ledger does not know.
     A Workday key already in core.external_ref that points at another account rejects the row.
  3. With --apply, writes the creates and updates and the Workday key (core.external_ref, object ledger_account) of
     every account the run accounts for, unchanged ones included, in one transaction; without it nothing is written.

Writes <out>/reconciliation.json (counts and reasons only). Reads the staging run only; never talks to Workday.
Applying a run from tenant data is refused until a least-privilege finance loader login exists (as HR-028 gives the
HR loader): a dry run of a tenant run is allowed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from staging import reconciliation  # noqa: E402
from staging.location import LocationError, manifest_sources, require_private_run, synthetic  # noqa: E402

TABLE = 'ledger_account'
TYPES = {'asset', 'liability', 'equity', 'revenue', 'expense'}


def psql(args, sql, stdin=None):
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *args, *(['-c', sql] if sql else [])],
                       input=stdin, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f'accounts: the database refused the load ({r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else "no message"})')
    return r.stdout.strip()


def staged(run: Path):
    m = json.loads((run / 'manifest.json').read_text())
    if m.get('contract_version') != 1:
        sys.exit(f'{run}: staging contract version {m.get("contract_version")} is not 1')
    entry = ((m.get('schemas') or {}).get('finance') or {}).get('tables', {}).get(TABLE)
    if not entry:
        sys.exit(f'{run}: the run has no finance.{TABLE}')
    f = run / entry['file']
    if hashlib.sha256(f.read_bytes()).hexdigest() != entry['sha256']:
        sys.exit(f'{f}: sha256 does not match the manifest')
    rows = pq.read_table(f).to_pylist()
    if len(rows) != entry['rows']:
        sys.exit(f'{f}: row count does not match the manifest')
    return m, entry, rows


def plan(rows, existing, refs=None):
    """(creates, updates, unchanged codes, rejected) from staged rows, {code: (name, type, id)} already in the ledger and
    {Workday key: internal id} already in external_ref."""
    refs = refs or {}
    creates, updates, unchanged, rejected, seen = [], [], [], {}, set()
    def reject(why):
        rejected[why] = rejected.get(why, 0) + 1
    for r in rows:
        code, name, typ = (r.get('code') or '').strip(), (r.get('name') or '').strip(), r.get('account_type')
        if not code or not name:
            reject('no_code_or_name')
        elif code in seen:
            reject('duplicate_code')
        elif typ not in TYPES:
            reject('unknown_account_type')
        elif code in refs and (code not in existing or refs[code] != existing[code][2]):
            reject('workday_key_points_at_another_account')
        elif code not in existing:
            creates.append({'code': code, 'name': name, 'account_type': typ, 'valid_from': str(r.get('valid_from') or '1900-01-01')})
        elif existing[code][1] != typ:
            reject('account_type_differs_from_ledger')
        elif existing[code][0] != name:
            updates.append({'code': code, 'name': name})
        else:
            unchanged.append(code)
        seen.add(code)
    return creates, updates, unchanged, rejected


def apply_sql(creates, updates, keep):
    """One transaction: creates, renames, and the Workday key of every account the run accounts for (keep: the codes
    planned unchanged), so an account that was already in the ledger gets its key too."""
    data = json.dumps({'creates': creates, 'updates': updates, 'keep': keep})
    tag = 'j' + secrets.token_hex(8)
    while tag in data:
        tag = 'j' + secrets.token_hex(8)
    return f"""begin;
create temp table _in on commit drop as select ${tag}${data}${tag}$::jsonb as d;
insert into ledger_account (code, name, account_type, valid_from)
  select c->>'code', c->>'name', c->>'account_type', (c->>'valid_from')::date from _in, jsonb_array_elements(d->'creates') c;
update ledger_account a set name = u->>'name' from _in, jsonb_array_elements(d->'updates') u where a.code = u->>'code';
insert into external_ref (system, object, external_id, internal_id)
  select 'workday', 'ledger_account', a.code, a.id from ledger_account a
  join (select c->>'code' code from _in, jsonb_array_elements(d->'creates') c
        union select u->>'code' from _in, jsonb_array_elements(d->'updates') u
        union select k from _in, jsonb_array_elements_text(d->'keep') k) k on k.code = a.code
  on conflict (system, object, external_id) do nothing;
commit;
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--apply', action='store_true')
    args, pg = ap.parse_known_args(argv)
    try:
        require_private_run(args.run)
    except LocationError as e:
        sys.exit(f'staging: {e}')
    if args.apply and not synthetic(manifest_sources(args.run)):
        sys.exit('accounts: applying a run from tenant data needs a least-privilege finance loader login, which does '
                 'not exist yet; run without --apply for the dry-run plan')
    m, entry, rows = staged(args.run)
    out = psql(pg, "select coalesce(json_agg(json_build_array(code, name, account_type, id)), '[]') from ledger_account")
    existing = {c: (n, t, i) for c, n, t, i in json.loads(out or '[]')}
    out = psql(pg, "select coalesce(json_object_agg(external_id, internal_id), '{}') from external_ref "
                   "where system = 'workday' and object = 'ledger_account'")
    refs = json.loads(out or '{}')
    creates, updates, unchanged, rejected = plan(rows, existing, refs)
    keep = [c for c in unchanged if c not in refs]
    if args.apply and (creates or updates or keep):
        psql(pg, None, stdin=apply_sql(creates, updates, keep))
    rep = reconciliation.report(entity='account', target='blueprint', mode='apply' if args.apply else 'dry_run',
                                run_id=m['run_id'], table=f'finance.{TABLE}', manifest_entry=entry,
                                to_create=len(creates), to_update=len(updates), unchanged=len(unchanged), rejected=rejected)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'reconciliation.json').write_text(json.dumps(rep, indent=1, sort_keys=True) + '\n')
    print(json.dumps(rep, sort_keys=True))
    return 0 if rep['balanced'] else 1


if __name__ == '__main__':
    sys.exit(main())
