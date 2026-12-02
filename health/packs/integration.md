# Integration pack: notes (TH-007)

Every query was run on the demo tenant on 2026-12-01 with `tenant_wql_query`, which is read-only. Live
aggregates are in `/mnt/project-files/tenant-health/runs/2026-12-01_integration.json`, and that file is not in the repo.
The fixture `health/fixtures/integration.json` is synthetic.

## Data sources used
- `allIntegrationEvents`: workdayID, sentOn, integrationSystem, integrationEventStatus, backgroundProcessCompletedWithWarnings
- `allIntegrationSystemsAudited`: scheduledFutureProcess, asOfEntryDateTimeOfLastCompletedOrCompletedWithWarningsIntegrationEvent, workdayAccount, contacts
- `allWorkdayAccounts`: isIntegrationUser, accountDisabledOrExpired, timeOfMostRecentSignOn
- HC-I-006 (ISUs allowed UI sessions) is in `access_change.json`, not here. On the same day, 29 of 36 enabled ISUs allowed UI sessions.
- `allCertificates`: validTo
- `scheduledFutureEIBsWithExceptions`

## Known limits
- **Window.** WQL has no relative date (`CURRENT_DATE - 30` returns a WQL error), so HC-I-001 and HC-I-011 use the
  runner token `sentOn >= "{{as_of-30d}}"`. On 2026-12-01 that is 2026-11-01, the date that was confirmed live.
  `runner.mjs` does not fill tokens yet, so on the fixture its two event checks come back `skipped`.
- **No per-system grouping.** The runner computes one tenant-wide count or rate, so it can't produce the catalogue's
  per-system failure and warning rates or consecutive-run streaks. WQL `GROUP BY` works and could feed a future `group_by` metric.
- **Excluded poller.** The pack leaves out the delivered "Bulk Integration Event Status" poller by its WID, because it is
  93% of events in the window. That WID was observed on this tenant and may differ on others.
- **Filtering on instance fields.** Instance fields come back as `{descriptor, id}` objects, so they are filtered in
  the WQL `WHERE` (by WID), not with `fail_when`.
- **Certificate expiry.** HC-I-007 uses `older_than_days` with -60, which means validTo is before as_of + 60 days.

## Compared with the prototype (UI Integration Events report, since 1 Nov)
- **Event count.** The prototype has 29 events from 3 systems. WQL returns 574 from 5 systems: the extra 545 are
  the delivered status poller (533) and a delivered migrator system (12). Without the poller the population is 41.
  The prototype's 29 match exactly: daily 24, weekly 4, one-off 1.
- **Failures.** 0 in both (green).
- **Warnings.** Both find the same 4 events, all from the one weekly system (4 of 4 runs). The prototype says
  amber/red for that system. The pack gives 4/41 = 9.8%, amber, tenant-wide.
- **Stale schedules.** The prototype is green for the daily and weekly systems. The pack checks the 14 systems
  that carry a scheduled future process on the system record (those two are not among them), and none of the 14 has
  completed a run in 35 days: red. These are different populations, so the results don't conflict.
- **Launched by an implementer account.** The prototype is amber (1 event). The live read agrees (the
  `ranAsSystemUser` of that event is an implementer account). HC-I-018 now checks this with a join (TH-003).
- **Checks the prototype doesn't have.** unused ISUs 33/36 (red), certificates 0/16
  (green), integrations with no owner contact 24/24 (red), scheduled future EIB exceptions 0 (green).

## HC-I-018 (launched by implementer or personal accounts), added by TH-003
- Anti join: the event's `ranAsSystemUser` against `SELECT workdayID FROM allWorkdayAccounts WHERE isIntegrationUser = true`.
  An event fails when its launching account is not an integration system user. That includes an account the list
  does not hold and an event with no launching account, so an unknown account is never read as fine.
- Any failing event is red (`amber_max` 0). The catalogue's amber needs a ticket and the run type (ad hoc or
  scheduled), which no read gives. Implementer and worker accounts are not told apart.
- The window is 90 days with no other WHERE on the events, the same text as the TH-018 bulk read of
  `allIntegrationEvents`, so the check replays offline. The account query is answered offline either from a bulk
  item with exactly that query, or by evaluating `isIntegrationUser = true` on the all-fields read of
  `allWorkdayAccounts`. With neither in the store the check is skipped, not guessed.
- More than `max_rows` (2000) events in the window is an `error` (`PopulationTruncated`), not a partial count.

## Catalogue checks not built, and why
- **HC-I-010 (API clients):** there is no WQL data source for API clients (searched "client" and "API"), no read
  operation in the map, and the RaaS "View API Clients" report would need a custom web-service report.
- **HC-I-013 (EIB/import load errors):** `Get_Import_Processes` requires `Request_References` and
  `Get_Import_Process_Messages` requires `Request_Criteria`, so neither lists records. There is no WQL import-process data source.
- **HC-I-009 (ISSG privileges):** this needs a delivered or custom RaaS report, and none is web-service enabled for
  `tenant_run_report`.
- **HC-I-019 (Integration Exception Audit):** the delivered audit is a task-based report and cannot be copied
  (Copy Standard Report to Custom Report does not list it). The pack instead runs a web-service copy of the delivered
  Integration Messages report and counts Error/Critical messages in the 30-day window. The owner and report name in
  the pack are specific to the demo tenant.
- **HC-I-002, 003, 004, 005, 014, 015, 016:** these are domain-specific (payroll, bank, payment, background check,
  benefits, PECI, worktag) and belong to other packs or need payroll/bank tagging first (TH-007 acceptance criterion).
