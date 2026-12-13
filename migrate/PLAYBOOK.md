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
| MIG-03 | code | A target client writes only when writes are switched on and the target environment or org is on the allow list | migrate/src/bc.js, migrate/src/targets/salesforce.js |
| MIG-04 | code | The source client is read-only: a token request, GETs and SOAP requests whose body is a `Get_` request, nothing else | migrate/src/workday.js |
| MIG-05 | code | A rejected row stops the apply: nothing is silently left out of a load | migrate/src/run.js |
| MIG-06 | code | Read back after every write: each source key must be found in the target after an apply, and a staged ledger batch is read back and must match the plan before it is posted, because posting cannot be undone | migrate/src/journals.js |
| MIG-07 | code | A write is never retried after a gateway timeout (503 or 504), since it may have been committed; only a throttled request (429) is resent | migrate/src/bc.js |
| MIG-08 | code | A period that does not balance, or names an account the target lacks, stops the run; posted entries are never changed | migrate/src/journals.js |
| MIG-09 | code | Person data loads only under a people scope signed off for that target; another target is not shown worker rows even on a dry run | migrate/src/run.js |
| MIG-10 | code | Cannot map: approval processes, which the target cannot create by API, become a plan for a person and a cannot-map report; the command refuses to apply them | migrate/src/approvals.js |
| MIG-11 | code | Every reader checks a staging run against the one written contract before it loads | staging/validate.py |
| MIG-12 | code | A run from tenant data is kept and read only in the private store, never inside the repository or the public site | staging/location.py |
| MIG-13 | code | A run's public output (a request run or the whole-run workflow) holds statuses, codes and size bands only; the full result is sealed and opened with a private key | migrate/cli.mjs |
| MIG-14 | code | Every setting string of four characters or more, and each part of every URL in the settings, is masked before a job's later steps print; settings live in a protected environment as secrets, never as variables (security/tests/test_public_logs.py checks the workflows) | .github/scripts/mask_settings.py |
| MIG-15 | code | A migration is started by a person, never on a schedule | .github/workflows/migrate-sync.yml |
| MIG-16 | code | Approvals and delegations open at cutover go on one manager's list each as carried, re-raise or closed; an item decided before cutover is never re-raised, and only what the target's own process can hold is carried | cutover/inflight.py |
| MIG-21 | code | A target other than Business Central runs through staging only, so its plan reads staged columns and never Workday | migrate/src/run.js |
| MIG-22 | code | A ledger history load needs the verified independent control (Workday's own trial balance by account). A difference between it and the loaded ledger stops that period and the next run, until it is zero or signed off in config/tb_signoffs.json for that exact amount by a named person who is not the account running the load and who committed the sign-off (git blame, noreply login only, never the author name; one signoffs list); the runner is the account Actions reports. Holds only while main is squash-only and protected; the owner must not both merge the load and sign | migrate/src/run.js |
| MIG-17 | process | API only. A step with no API (a browser, a person clicking) is raised with the owner before it is done | review |
| MIG-18 | process | The owner sees the plan and approves before the first write to a new target, a new company or a new environment | review |
| MIG-19 | process | New credentials, new API client scopes and any change to the source tenant's configuration need the owner's approval each time, even under a standing approval | review |
| MIG-20 | process | Rehearse in a sandbox company that can be reset before any production target | review |

## Order of load

Every step moves one company: a run names exactly one source company and one target company, with that company's
ledger map, and refuses to start otherwise (INT-032). Companies are migrated, checked and signed off one at a time.

1. **Setup**: chart of accounts, dimensions and their values, accounting periods. Where the target's API cannot
   write them, build a configuration package in code, load it through the target's automation API and read it back.
2. **Master data** in the config's load order: currencies, customers, suppliers and their ledger, then people. Each entity is planned as create,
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
  missing or different. Trust the read-back, not the target's own success response.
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
2. **Review found that a write retried after a gateway timeout could post twice**, because the target may already
   have committed it. *Instead:* never retry a write after a timeout; the next run rebuilds what is still unposted
   (MIG-07).
3. **A settings value was a repository variable**, which Actions prints in clear in every job log. *Instead:* keep
   settings as secrets in a protected environment and mask every part of them first (MIG-14).
4. **A scheduled daily sync was built** although the goal was a one-time move off Workday. *Instead:* start
   migrations by hand with a dry run by default (MIG-15), and confirm what the route is for before building.
5. **Each loader had its own extract**, so the same chart of accounts could be read two ways. *Instead:* extract
   once into the private store and have every loader read that copy and write the same reconciliation report
   (MIG-11, MIG-12).
6. **The source had no list for some master data** (customers). *Instead:* derive the list from the ledger's own
   lines, and say in the report that only parties with activity are covered.
7. **A data source needed a filter or prompt values** and failed without them. *Instead:* list a source's filters
   before writing the query, and keep tenant-specific prompt values in the protected settings, not the repository.
8. **A connection failed with a valid-looking token** and the error alone did not say why. *Instead:* have the
   connection check print the token's non-secret claims, so a missing permission or a disabled app shows at once.
9. **A carried approval was loaded in its own shape, not the live process's**, so review found it could be loaded
   but never decided. *Instead:* load an in-flight process in exactly the shape the live process writes, and test
   it through to completion (MIG-16).

## Adding a target adapter

1. Implement the five calls in `migrate/src/adapter.js` style; plan only from staged columns.
2. Add the target to the people scope and get it signed off (MIG-09).
3. Map what fits; route the rest to a plan or a cannot-map report (MIG-10).
4. Add tests on fixtures: a stub run through the framework, a dry run that writes nothing, a rerun that changes nothing.
5. Rehearse in a sandbox (MIG-20), read back field by field (`verify`), then ask the owner (MIG-18).
6. If the adapter enforces a new rule, add it to the table above and mark the code.
