# Migration playbook

The rules every migration off Workday follows, and what moving a Workday company to Business Central taught us.
It is written for whoever adds the next target adapter (another ERP, an HR system, a CRM). It names roles, never
people, accounts or tenants (INT-033).

A migration here runs **source adapter, then staging, then target adapter** (INT-029): one extract client reads
Workday (`migrate/src/workday.js`), the rows land in the blueprint tables and a staging run checked against one
contract (`staging/README.md`), and a target adapter answers five calls: capabilities, inspect, plan, apply,
reconcile (`migrate/src/adapter.js`). A new target needs only a target adapter, and its plan reads staged columns only.

## Roles

| Role | Does |
|---|---|
| Owner | Decides what the migration is for and approves every first write to a target, every new credential and every change to the source tenant's configuration |
| Operator | Starts runs by hand, reads the reports, takes a stopped run to the owner |
| Scope approver | Signs off the people data scope for a target: which worker fields may move. Not the operator |
| Adapter author | Writes and tests a target adapter against staged rows only |
| Reviewer | A fresh reviewer for each change to the pipeline, before it merges |

## Rules

The `kind` column says how each rule is held. A **code** rule names the file that enforces it, and that file carries
the comment `MIGRATION RULE <id>` where it does. `migrate/test/playbook.test.js` fails when a marked rule is missing
from this table, when a code rule's file no longer carries its marker, or when an id is listed twice. A **process**
rule is held by people and review.

| id | kind | rule | enforced in |
|---|---|---|---|
| MIG-01 | code | Load in order: setup (chart, dimensions, periods), then master data in the config's load order, then ledger history one period at a time from oldest to newest, then open items; a step that is not clean stops the run before the next | migrate/src/run.js |
| MIG-02 | code | Dry run is the default: nothing is written without `--apply`, and the manual workflow's apply box starts unticked | migrate/cli.mjs |
| MIG-03 | code | The target client writes only when writes are switched on and the target environment is on the allow list | migrate/src/bc.js |
| MIG-04 | code | The source client is read-only: a token request, GETs and SOAP `Get_` requests it builds itself, nothing else | migrate/src/workday.js |
| MIG-05 | code | A rejected row stops the apply: nothing is silently left out of a load | migrate/src/run.js |
| MIG-06 | code | Read back after every write: each source key must be found in the target after an apply, and a staged ledger batch is read back and must match the plan before it is posted, because posting cannot be undone | migrate/src/journals.js |
| MIG-07 | code | A write is never retried after a gateway timeout, since it may have been committed; only reads retry | migrate/src/bc.js |
| MIG-08 | code | A period that does not balance, or names an account the target lacks, stops the run; posted entries are never changed | migrate/src/journals.js |
| MIG-09 | code | Person data loads only under a people scope signed off for that target | migrate/src/run.js |
| MIG-10 | code | Cannot map: what the target cannot hold becomes a plan for a person or a cannot-map report, never an improvised load | migrate/src/approvals.js |
| MIG-11 | code | Every reader checks a staging run against the one written contract before it loads | staging/validate.py |
| MIG-12 | code | A run from tenant data is kept and read only in the private store, never inside the repository or the public site | staging/location.py |
| MIG-13 | code | Public outputs hold statuses, codes and size bands only; full results are sealed and opened with a private key | migrate/cli.mjs |
| MIG-14 | code | Every tenant detail in the settings is masked before a job prints anything, and settings live in a protected environment as secrets, never as variables | .github/scripts/mask_settings.py |
| MIG-15 | code | A migration is started by a person, never on a schedule | .github/workflows/migrate-sync.yml |
| MIG-16 | code | Approvals and delegations open at cutover go on one manager's list each as carried, re-raise or closed; an item decided before cutover is never re-raised, and only what the target's own process can hold is carried | cutover/inflight.py |
| MIG-17 | process | API only. A step with no API (a browser, a person clicking) is raised with the owner before it is done | review |
| MIG-18 | process | The owner sees the plan and approves before the first write to a new target, a new company or a new environment | review |
| MIG-19 | process | New credentials, new API client scopes and any change to the source tenant's configuration need the owner's approval each time, even under a standing approval | review |
| MIG-20 | process | Rehearse in a sandbox company that can be reset before any production target | review |

## Order of load

1. **Setup**: chart of accounts, dimensions and their values, accounting periods. Where the target's API cannot
   write them, build a configuration package in code, load it through the target's automation API and read it back.
2. **Master data** in load order: currencies, suppliers, customers, then people. Each entity is planned as create,
   update or skip against what the target holds, so a second run of the same data writes nothing.
3. **Ledger history**, one period at a time from oldest to newest, each reconciled by account before the next.
4. **Open items**, posted against their party with the control account as the balancing account, so the ledger nets
   to zero and the sub-ledgers gain the items.
5. **Reconcile**: the source's own control totals by period against the target's ledger.
6. **At cutover**: the approvals and delegations still open (`cutover/README.md`): carried, re-raise or closed, one
   list per manager.

## Dry run, apply and read-back

- Run every command dry first. A dry run with rejected rows is not a green light: the apply would stop there.
- Apply only what the dry run showed. After the apply, the pipeline reads back what it wrote and stops if anything is
  missing or different. The target's own success counts are not evidence (one reported zero records on success).
- A rerun is safe: already-posted periods and documents come back as `already_posted`, and plans skip what matches.

## Sign-off

- The scope approver signs off the people scope (`migrate/config/people_scope.json`, `migrate/PEOPLE_SCOPE.md`) for a
  named target. A changed scope needs a new sign-off. The sign-off records a role, not a name.
- The owner signs off the first write to each new target, company or environment (MIG-18).

## Secrets and public logs

- The repository and its Actions logs are public. Secrets and every tenant-identifying setting live in a protected
  environment that only main can use; a pull request never runs with them.
- Request files run main's pipeline code with those credentials, so new code runs live only after it merges.
- Never commit credentials, tenant ids or exports. A secret pasted into a chat is rotated.

## The cannot-map pattern

When the target has no home for something (positions, compensation, approval processes, a workflow with no create
API), the pipeline does not improvise. It writes either a plan a person carries out (approval workflows become a build
list) or a cannot-map report saying what was left behind and why. Both hold counts and definitions, never records.

## Lessons

Each says what happened and what to do instead.

1. **A doc-inferred approval chain was wrong.** Chains read from documentation did not match the tenant. *Instead:*
   read the tenant's own definitions and step history before mapping a process.
2. **The target reported zero records after a successful package import.** *Instead:* read back by key after every
   write and trust only the read-back (MIG-06).
3. **A write timed out at the gateway but had been committed.** Retrying would have posted twice. *Instead:* never
   retry a write; the next run rebuilds what is still unposted (MIG-07).
4. **A settings value was a repository variable**, which Actions prints in clear in every job log. *Instead:* keep
   settings as secrets in a protected environment and mask every part of them first (MIG-14).
5. **A scheduled daily sync was built** although the goal was a one-time move off Workday. *Instead:* start
   migrations by hand with a dry run by default (MIG-15), and confirm what the route is for before building.
6. **Each loader had its own extract**, so the same chart of accounts could be read two ways. *Instead:* extract
   once into the private store and have every loader read that copy and write the same reconciliation report
   (MIG-11, MIG-12).
7. **The source had no list for some master data** (customers). *Instead:* derive the list from the ledger's own
   lines, and say in the report that only parties with activity are covered.
8. **A data source needed a filter or prompt values** and failed without them. *Instead:* list a source's filters
   before writing the query, and keep tenant-specific prompt values in the protected settings, not the repository.
9. **A target application registration showed enabled on its card but disabled in the list**, and every call failed.
   *Instead:* check the list view after enabling, and have the connection check print non-secret token claims.
10. **A carried approval was loaded in its own shape, not the live process's**, so review found it could be loaded
    but never decided. *Instead:* load an in-flight process in exactly the shape the live process writes, and test
    it through to completion (MIG-16).
11. **A browser step crept into setup.** *Instead:* raise any step without an API with the owner first (MIG-17).
12. **Big payloads from broad schema searches.** *Instead:* search source schemas with narrow terms.

## Adding a target adapter

1. Implement the five calls in `migrate/src/adapter.js` style; plan only from staged columns.
2. Add the target to the people scope and get it signed off (MIG-09).
3. Map what fits; route the rest to a plan or a cannot-map report (MIG-10).
4. Add tests on fixtures: a stub run through the framework, a dry run that writes nothing, a rerun that changes nothing.
5. Rehearse in a sandbox (MIG-20), read back field by field (`verify`), then ask the owner (MIG-18).
6. If the adapter enforces a new rule, add it to the table above and mark the code.
