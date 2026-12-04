# Cutover: in-flight approvals per manager (INT-026)

On cutover day some requests are still open in Workday: requisitions, expense reports, supplier invoices and job
changes waiting on a manager, and delegations in force. The migration moves master data and balances; this tool makes
sure none of those open items is lost between the two systems.

```
python3 -m cutover.inflight <open_items.json> --cutover 2026-07-01 --target blueprint --run-id go-live
```

Each open item goes on exactly one manager's list, with one outcome:

| Outcome | When |
|---|---|
| closed | decided in Workday before cutover (never re-raised), or a delegation that ended before cutover |
| carried | blueprint target: continues as a `bp_instance` with its open approval `bp_task` (job change: `change_job` / `manager_approval`; requisition, expense report, supplier invoice: `fin_document_approval` / `line_approval`), or as a dated `task_delegation` from cutover |
| re_raise | Business Central target: the requester raises it again, because Business Central has no API that starts an approval workflow |

Approvals go on the list of the manager they await, delegations on the delegator's list, and an item naming no
manager on the `unassigned` list for HR operations. A manager sees (`manager_list`) the items awaiting them, the
delegations they gave or received, and the open approvals of a manager who delegated to them, nothing else.

## Output

Written to `<WDMAP_SNAPSHOT_DIR>/cutover/<run id>` (the private store, ASM-005), folder mode 0700. `--out` picks
another folder; for tenant data it may not be inside this repository, a git work tree or a `public/` folder
(`staging/location.py`). Lists are never committed or published.

- `report.json`: items extracted and listed (they must be equal: the run exits 1 otherwise), outcomes by kind
- `lists/<hash>.json`: one per manager, named by a hash of the manager's Workday id
- `landing.json`: the `bp_instance`, `bp_task` and `task_delegation` rows carried items become, with ids stable across
  reruns. People are still Workday ids; the loader resolves them through `external_ref` (a later slice).

The extract is JSON: `{"source": ..., "items": [...]}`; the fields are listed in `cutover/inflight.py`. A source
starting `synthetic:` may be written anywhere. Tests: `tests/test_cutover_inflight.py`.
