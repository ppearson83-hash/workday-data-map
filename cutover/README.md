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
| re_raise (delegation) | every delegation still in force: only the delegator may hand someone their approvals, so each delegator re-creates theirs in the approvals inbox (`inbox_delegate`, with its checks). The list says why when the inbox could not hold it as it stands (no end date, longer than a year, scoped to some processes) |
| re_raise (finance item) | the extract does not name who raised it, so the inbox could not stop them approving their own |
| re_raise (job change) | the extract does not carry the proposed change (`request`), so approving it in the blueprint could apply nothing |
| carried | blueprint target: continues as a `bp_instance` with its open approval `bp_task` (job change: `change_job` / `manager_approval`; requisition, expense report, supplier invoice: `fin_document_approval` / `line_approval`) |

At load (`cutover/load.py`), a carried requisition, expense report or supplier invoice (INT-043) is written as a draft from the copy staging holds for it (`node migrate/cli.mjs stage --entity draft_document`, then `--staging-run <that run>`), and finance `fin_load_inflight` submits it through the blueprint's own routing (FIN-021) for the Workday requester. It loads only when the requester holds `finance_accountant` or `finance_controller` for the company, every row it names (company, supplier or worker, accounts, worktag values) was loaded, the blueprint's submission checks pass, and the approvers the blueprint routes it to are exactly the people Workday is waiting on, with no fallback approver. Otherwise it is re-raised with the reason. Expect many requisitions and expense reports to be re-raised for the first condition: in Workday they are usually raised by employees with no finance role, and the blueprint asks one of whoever submits. Draft journals are not carried: the blueprint posts a journal whole and has no draft journal, so they stay on the list to be entered again. A Business Central target re-raises everything, because Business Central has no API that starts an approval workflow.
| re_raise | Business Central target: the requester raises it again, because Business Central has no API that starts an approval workflow |

Approvals go on the list of the manager they await, delegations on the delegator's list, and an item naming no
manager on the `unassigned` list for HR operations (`manager_list(lists, 'unassigned')`). An unknown status, or a person id that is not text, stops the run rather than filing an item by guesswork. A manager sees (`manager_list`) the items awaiting them, the
delegations they gave or received, and the open approvals of a manager whose delegation to them is in force on
cutover day, nothing else. Carried finance items keep the requester as the process subject and initiator, as
FIN-021 starts them, so nobody approves their own document through a carried delegation.

Before the load (`cutover/load.py`, core 0062), the blueprint's role assignments must be loaded: a carried job change
is re-raised unless its requester holds a role that could raise it for that person, and unless the Workday approver is
the manager the blueprint routes it to.

## Output

Written to `<WDMAP_SNAPSHOT_DIR>/cutover/<run id>` (the private store, ASM-005), folder mode 0700. `--out` picks
another folder; for tenant data it may not be inside this repository, a git work tree or a `public/` folder
(`staging/location.py`). Lists are never committed or published.

- `report.json`: items extracted, and items listed counted back from the list files written (they must be equal: the run exits 1 otherwise), outcomes by kind
- `lists/<hash>.json`: one per manager, named by a hash of the manager's Workday id
- `landing.json`: the `bp_instance`, `bp_task` (with the process's assignee role, owning role and `waiting_on`)
  and `fin_document_approval` rows (`task_delegation` is always empty) carried items become, with ids stable across reruns. People and
  documents are still Workday ids. The loader (the next slice) resolves them through `external_ref`. It turns an
  item into re_raise when its document or person was not loaded, because only a `fin_document_approval` row lets
  the process move its document. The loader also fills that row's `submitted_on` and `routed_hash`.

The extract is JSON: `{"source": ..., "items": [...]}`; the fields are listed in `cutover/inflight.py`. A source
starting `synthetic:` may be written anywhere. Tests: `tests/test_cutover_inflight.py`.

## Extract and load (slice 2)

```
node migrate/cli.mjs cutover-extract --run-id go-live        # Workday -> <store>/staging/go-live/open_items.json
python3 -m cutover.inflight <store>/staging/go-live/open_items.json --cutover 2026-07-01 --target blueprint --run-id go-live
python3 -m cutover.load --run <store>/cutover/go-live --run-by "name" [-U cutover_login -d db]          # dry run
python3 -m cutover.load --run <store>/cutover/go-live --run-by "name" --apply [-U cutover_login -d db]
```

- `cutover-extract` reads each kind from the source named in the pipeline config (`cutover.sources`, any extract
  kind of the one client, `migrate/src/inflight.js`). It maps columns by path and statuses through `status_map`. A
  status it cannot map stops the run, so a decided item is never read as open. Its report holds counts only.
- `cutover.load` writes the carried rows through `core_load_inflight()` (core migration 0062) inside one load batch.
  A dry run makes the same calls and rolls them back. Each item comes back loaded, already_loaded (a rerun) or
  re_raise with the reason. For example, the approver was not loaded, the approver is the person the change is about
  or who raised it, a position the change names was not loaded, the requester holds no role that could raise it, or
  the Workday approver is not the manager the blueprint routes it to. Every delegation is re-raised. `<run>/load_report.json` holds the outcome per item; the screen shows counts only.
- The login for a tenant run is granted `core_loader` and `core_cutover_loader` and nothing above them. It has no table
  rights:

  ```sql
  create role cutover_load login password '...';   -- the password stays with whoever runs the load
  grant core_loader, core_cutover_loader to cutover_load;
  ```
- Finance items are re-raised for now. Staging does not yet carry draft finance documents, and only the Finance
  module's routing (FIN-021) may start their approval, by line dimensions.

Tests: `blueprint/core/tests/test_cutover_inflight_load.py`, and the cutover-extract test in `migrate/test/migrate.test.js`.
