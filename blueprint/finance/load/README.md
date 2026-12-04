# Finance loaders (INT-023)

`accounts.py` loads the chart of accounts from a staging run into `ledger_account`. The Business Central setup reads
the same staged copy (`node migrate/cli.mjs setup --from-run <run>`), and both write the shared reconciliation report
(`staging/reconciliation.py`), so their source counts match. See `staging/ENTITIES.md`.

```bash
node migrate/cli.mjs stage --entity account --run-id <id>        # extract once into <WDMAP_SNAPSHOT_DIR>/staging/<id>
python3 blueprint/finance/load/accounts.py --run <WDMAP_SNAPSHOT_DIR>/staging/<id> --out <report dir> -d <db>   # dry run
```

| Staged account | Result |
|---|---|
| New code | created, with its Workday key in `external_ref` |
| Holds this Workday key, same name and type | unchanged |
| A load created it, new name | name updated |
| No Workday key yet, same name and type | unchanged, and given its Workday key |
| The application created it (keyed or not), other name | rejected (`account_not_from_workday_name_differs`): the application's account is not the load's to rename |
| Holds another Workday key (the ledger renamed its code) | rejected (`account_has_another_workday_key`) |
| Same code, other account type | rejected (`account_type_differs_from_ledger`): a ledger never retypes an account under its postings |
| Workday key already pointing at another account | rejected (`workday_key_points_at_another_account`) |
| Repeated code, blank code or name, code over 64 or name over 300 characters, unknown type | rejected |

Without `--apply` nothing is written. `--apply` needs `--run-by` and opens a load batch (FIN-023) that names who ran it.

## The loader login (FIN-034)

A run from tenant data is applied only by a login granted `core_loader` and `fin_ledger_loader` and nothing above
them: not a superuser, BYPASSRLS, the ledger's owner or `core_app`. This is modelled on the HR loader's HR-028.

```sql
create role ledger_load login password '...';   -- the password stays with whoever runs loads, never in the repo
grant core_loader, fin_ledger_loader to ledger_load;
```

`fin_ledger_loader` has no table rights. It reads the chart through `fin_load_accounts_chart()` and writes it only
through `fin_load_accounts()` (`blueprint/finance/schema.sql`), which:

- checks the login itself (a `fin_ledger_loader` member whose writer kind is loader, or the owner) and every plan row
- needs a load batch the session opened and still holds
- creates new codes, renames only accounts a load created, and adds a key only to an account whose name and type
  already match; an account keyed that way stays the application's and is never renamed by a load
- takes the plan on stdin, so a chart of any size fits; its errors carry the message only, never a row
- never changes an account type, deletes, or writes any other column
- records every row it writes in `load_batch_row`

Synthetic runs may also run as the owner. A tenant run is read only from the private store (`staging/location.py`).
The report holds counts and reasons, never account names. Tests: `blueprint/finance/tests/test_ledger_loader.py`.
