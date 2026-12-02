# Access and change pack (TH-005) notes

Pack: `access_change.json`. Fixture: `../fixtures/access_change.json` (synthetic). Every query in the pack was run
read-only on the demo tenant on 2026-12-01; the data source is named in each check's `notes`.

## Rolling the window

HC-C-007, HC-C-008 and HC-C-011 have a fixed window (`2026-11-01`, `2026-12-01T00:00:00Z`) in the query text,
because the runner has no date templating. Replace those dates before each run (window = last 30 days).

## Live data source facts found while building

- `allSystemAccountSignons` fails without a data source filter. Working form:
  `FROM allSystemAccountSignons (dataSourceFilter = workdaySystemAccountSignonsInRange, fromMoment = "...", toMoment = "...")`.
  It does not return `workdayID` to the integration user, so HC-C-011 has no evidence ids.
- `allWorkdayAccounts.formerWorker` is always empty; use `allTerminatedEmployees.hasWorkdayAccount` for leavers.
- `delegationHistory` needs a `worker` prompt and `currentDelegationsByOrganization` needs `organizations`, so
  HC-C-009 uses SOAP `Integrations/Get_Business_Process_Delegations` (0 rows live, so its field names are unverified).

## Catalogue checks in TH-005 scope that are not in the pack

| Check | Why not |
|---|---|
| HC-C-001 (second and third counts) | Sign-on after termination needs a per-account join of sign-ons to termination date. Retained roles need role assignments by worker. WQL here cannot join across data sources |
| HC-C-003 SoD conflicts | Needs BP security policies (initiate/approve per group) by BP type and a toxic-pair rule set. No tenant-wide WQL source for BP policies. Score it from the SEC-009 lens instead |
| HC-C-004 approvals skipped | Needs BP event step history (`stepSkipped`) on a tenant-wide event source; `delegationHistory` has the field but is per worker |
| HC-C-005 user access review | The review register is held outside Workday |
| HC-C-006 grants outside a request | Needs the Assign User-Based Security Group event per grant; no tenant-wide read source found |
| HC-C-010 key reports changed (IPE) | Needs the customer's list of validated reports and a baseline |
| HC-C-014 Modify on sensitive domains | `allDomainSecurityPolicies.permissions` is a multi-instance without the View/Modify/Get/Put split by group; needs the Domain Security Policy Summary report (RaaS), which has no owner/report name here |
| HC-C-017 audit logging on | Tenant setup and `list_user_activity_logs` are not reachable with the read tools |
| HC-C-025 Security Exception Audit | Delivered report, not web-service enabled; `tenant_run_report` needs a RaaS copy |
| HC-C-013 (rest) | Tenant Proxy Access Policy and proxy sessions are not readable; only constrained user proxy policies are |
| HC-I-008 unused ISUs | Possible (`allWorkdayAccounts.timeOfMostRecentSignOn`, live: 33 of 36 enabled ISUs with no sign-on in 90 days) but belongs in the integration pack |
