"""INT-023 and FIN-034: load the chart of accounts from a staging run into the blueprint ledger (ledger_account).

The same staged copy feeds the Business Central setup (node migrate/cli.mjs setup --from-run <run>); both write the
shared reconciliation report (staging/reconciliation.py), so their source counts can be compared line for line.

    python3 blueprint/finance/load/accounts.py --run <staging run> --out <report dir> [--apply --run-by NAME] [psql args...]

  1. Checks the run is where it may be (a tenant run only in the private store, staging/location.py), the manifest
     (contract version 1) and the staged file's rows and sha256.
  2. Matches each staged account to the ledger by its code, through fin_load_accounts_chart():
       new code                                   created, with its Workday key
       holds this Workday key, same name and type unchanged
       a load created it, new name                renamed
       no Workday key yet, same name and type     unchanged, and given its Workday key
       the application created it, other name     rejected: the application's account is not the load's to rename
       other account type                         rejected: a ledger never retypes an account under its postings
       the account holds another Workday key, or this key points at another account: rejected
     as are a repeated code, a blank code or name, a code over 64 or a name over 300 characters and a type the
     ledger does not know.
  3. With --apply, opens a load batch and writes the plan through fin_load_accounts() in one transaction; without it
     nothing is written.

A run from tenant data is applied only by a login granted core_loader and fin_ledger_loader and nothing above it
(not a superuser, BYPASSRLS, a table owner or core_app): FIN-034, modelled on the HR loader's HR-028. That login has
no table rights; it reads and writes the chart only through the two functions. Synthetic runs may also run as the owner.

Writes <out>/reconciliation.json (counts and reasons only). Reads the staging run only; never talks to Workday.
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
from staging.validate import ContractError, validate  # noqa: E402
from staging.location import LocationError, manifest_sources, require_private_run, synthetic  # noqa: E402

TABLE = 'ledger_account'
TYPES = {'asset', 'liability', 'equity', 'revenue', 'expense'}


def psql(args, sql, stdin=None, variables=None):
    v = [x for k, val in (variables or {}).items() for x in ('-v', f'{k}={val}')]
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *v, *args, *(['-c', sql] if sql else [])],
                       input=stdin, capture_output=True, text=True)
    if r.returncode:
        err = [line for line in r.stderr.splitlines() if line.startswith(('ERROR:', 'FATAL:', 'psql:'))]
        sys.exit(f'accounts: the database refused the load ({(err[0] if err else "no message")[:200]})')
    return r.stdout.strip()


def staged(run: Path):
    try:
        m = validate(run)   # INT-029: the one contract check
    except ContractError as e:
        sys.exit(f'staging: {e}')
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


def plan(rows, chart):
    """(creates, updates, keep, unchanged count, rejected) from staged rows and fin_load_accounts_chart() rows
    (code, name, type, id, workday_key, loaded: a load created the account)."""
    ledger = {c: (n, t, i, k, ld) for c, n, t, i, k, ld in chart if n is not None}
    key_at = {k: i for c, n, t, i, k, ld in chart if k is not None}      # Workday key -> account id
    creates, updates, keep, unchanged, rejected, seen = [], [], [], 0, {}, set()
    def reject(why):
        rejected[why] = rejected.get(why, 0) + 1
    for r in rows:
        code, name, typ = (r.get('code') or '').strip(), (r.get('name') or '').strip(), r.get('account_type')
        known = ledger.get(code)
        if not code or not name:
            reject('no_code_or_name')
        elif code in seen:
            reject('duplicate_code')
        elif len(code) > 64 or len(name) > 300:              # fin_load_accounts() refuses these too
            reject('code_or_name_too_long')
        elif typ not in TYPES:
            reject('unknown_account_type')
        elif code in key_at and (known is None or key_at[code] != known[2]):
            reject('workday_key_points_at_another_account')
        elif known is None:
            creates.append({'code': code, 'name': name, 'account_type': typ, 'valid_from': str(r.get('valid_from') or '1900-01-01')})
        elif known[3] is not None and known[3] != code:
            reject('account_has_another_workday_key')
        elif known[1] != typ:
            reject('account_type_differs_from_ledger')
        elif (known[3] is None or not known[4]) and known[0] != name:
            reject('account_not_from_workday_name_differs')
        elif known[3] is None:
            keep.append({'code': code, 'name': name, 'account_type': typ})
            unchanged += 1
        elif known[0] != name:
            updates.append({'code': code, 'name': name})
        else:
            unchanged += 1
        seen.add(code)
    return creates, updates, keep, unchanged, rejected


def login_kind(pg):
    """fin_ledger_loader for a login granted fin_ledger_loader and core_loader and nothing above them; else other."""
    r = subprocess.run(['psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', *pg, '-c', """select case when r.rolsuper or r.rolbypassrls
                                      or pg_has_role(session_user, (select relowner from pg_class where oid = 'ledger_account'::regclass), 'usage')
                                      or pg_has_role(session_user, 'core_app', 'member') then 'other'
                                    when pg_has_role(session_user, 'fin_ledger_loader', 'member')
                                     and pg_has_role(session_user, 'core_loader', 'member') then 'fin_ledger_loader'
                                    else 'other' end
                       from pg_roles r where r.rolname = session_user"""], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else 'other'   # no ledger or no such role: not the loader


def apply_sql(creates, updates, keep, run_by, source):
    """One transaction: open a load batch, write through fin_load_accounts(), close the batch. The short values go in
    as psql variables (-v), quoted by psql. The plan can be far larger than one argument may be (128 KiB on Linux), so
    it goes on stdin, in a dollar quote whose tag is checked not to occur in it; never pasted unquoted into the SQL."""
    plan = json.dumps({'creates': creates, 'updates': updates, 'keep': keep})
    tag = '$plan_' + secrets.token_hex(8) + '$'
    if tag in plan:
        sys.exit('accounts: could not quote the plan')
    return f"""begin;
select core_open_load_batch(:'run_by', :'source');
select fin_load_accounts({tag}{plan}{tag}::jsonb);
select core_close_load_batch();
commit;
""", {'run_by': run_by, 'source': source}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--run', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--run-by', help='the person running the load, by name or work email (on the load batch; needed with --apply)')
    args, pg = ap.parse_known_args(argv)
    try:
        require_private_run(args.run)
    except LocationError as e:
        sys.exit(f'staging: {e}')
    tenant = not synthetic(manifest_sources(args.run))
    if args.apply and not (args.run_by or '').strip():
        sys.exit('accounts: --apply needs --run-by, the person running the load')
    if args.apply and tenant and login_kind(pg) != 'fin_ledger_loader':
        sys.exit('accounts: a run from tenant data is applied only by the least-privilege finance loader login '
                 '(granted core_loader and fin_ledger_loader, nothing above them: FIN-034)')
    m, entry, rows = staged(args.run)
    chart = json.loads(psql(pg, "select coalesce(json_agg(json_build_array(code, name, account_type, id, workday_key, loaded)), '[]') "
                                "from fin_load_accounts_chart()") or '[]')
    creates, updates, keep, unchanged, rejected = plan(rows, chart)
    if args.apply and (creates or updates or keep):
        sql, variables = apply_sql(creates, updates, keep, args.run_by.strip(), f"staging:{m['run_id']}")
        psql(pg, None, stdin=sql, variables=variables)
    rep = reconciliation.report(entity='account', target='blueprint', mode='apply' if args.apply else 'dry_run',
                                run_id=m['run_id'], table=f'finance.{TABLE}', manifest_entry=entry,
                                to_create=len(creates), to_update=len(updates), unchanged=unchanged, rejected=rejected)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / 'reconciliation.json').write_text(json.dumps(rep, indent=1, sort_keys=True) + '\n')
    print(json.dumps(rep, sort_keys=True))
    return 0 if rep['balanced'] else 1


if __name__ == '__main__':
    sys.exit(main())
