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
| Same code, name and type | unchanged (its Workday key is added if missing) |
| Same code, new name | name updated |
| Same code, other account type | rejected (`account_type_differs_from_ledger`): a ledger never retypes an account under its postings |
| Workday key already pointing at another account | rejected (`workday_key_points_at_another_account`) |
| Repeated code, blank code or name, unknown type | rejected |

Without `--apply` nothing is written. `--apply` on a run from tenant data is refused until a least-privilege finance
loader login exists (as HR-028 gives the HR loader); synthetic runs can be applied. A tenant run is read only from the
private store (`staging/location.py`). The report holds counts and reasons, never account names.
