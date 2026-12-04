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
| re_raise (delegation) | a delegation with no end date, one that starts after it ends, or one not naming two different people: the approvals inbox holds only dated delegations between two people |
| re_raise (finance item) | the extract does not name who raised it, so the inbox could not stop them approving their own |
| re_raise (job change) | the extract does not carry the proposed change (`request`), so approving it in the blueprint could apply nothing |
| carried | blueprint target: continues as a `bp_instance` with its open approval `bp_task` (job change: `change_job` / `manager_approval`; requisition, expense report, supplier invoice: `fin_document_approval` / `line_approval`), or as a dated `task_delegation` from cutover (Workday's end date is the last day, so the range is `[from, to + 1 day)`) |
| re_raise | Business Central target: the requester raises it again, because Business Central has no API that starts an approval workflow |

Approvals go on the list of the manager they await, delegations on the delegator's list, and an item naming no
manager on the `unassigned` list for HR operations (`manager_list(lists, 'unassigned')`). An unknown status, or a person id that is not text, stops the run rather than filing an item by guesswork. A manager sees (`manager_list`) the items awaiting them, the
delegations they gave or received, and the open approvals of a manager whose delegation to them is in force on
cutover day, nothing else. Carried finance items keep the requester as the process subject and initiator, as
FIN-021 starts them, so nobody approves their own document through a carried delegation.

## Output

Written to `<WDMAP_SNAPSHOT_DIR>/cutover/<run id>` (the private store, ASM-005), folder mode 0700. `--out` picks
another folder; for tenant data it may not be inside this repository, a git work tree or a `public/` folder
(`staging/location.py`). Lists are never committed or published.

- `report.json`: items extracted, and items listed counted back from the list files written (they must be equal: the run exits 1 otherwise), outcomes by kind
- `lists/<hash>.json`: one per manager, named by a hash of the manager's Workday id
- `landing.json`: the `bp_instance`, `bp_task` (with the process's assignee role, owning role and `waiting_on`),
  `task_delegation` and `fin_document_approval` rows carried items become, with ids stable across reruns. People and
  documents are still Workday ids. The loader (the next slice) resolves them through `external_ref`. It turns an
  item into re_raise when its document or person was not loaded, because only a `fin_document_approval` row lets
  the process move its document. The loader also fills that row's `submitted_on` and `routed_hash`.

The extract is JSON: `{"source": ..., "items": [...]}`; the fields are listed in `cutover/inflight.py`. A source
starting `synthetic:` may be written anywhere. Tests: `tests/test_cutover_inflight.py`.
