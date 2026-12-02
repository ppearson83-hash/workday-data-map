# Agents and activity (ACT)

Three questions about a customer's Workday, answered from data Workday already keeps:

1. **Which Workday agents do they use?** Workday's delivered (first-party) agents and the release features they track.
2. **Who has delegated Workday to an agent?** People who let an API client (an AI agent, script or tool) sign in as them with OAuth.
3. **What did one person do, and when?** A timeline per person: sign-ons, access grants and business processes, navigable by person, day and event type.

## How each question is answered

All sources are WQL data sources, listed with their query templates and verification status in [sources.json](sources.json).
Every one marked `verified` ran live against the demo tenant on 2026-12-02 as the MCP user.

| Question | Source (WQL) | What it shows |
|---|---|---|
| 1 | `allAgentDefinitions` | Every agent the tenant offers, who built it (Workday or the customer), its skills, and whether it is registered |
| 1 | `allAgentRegistrations` | What the customer switched on: active or not, registration and activation dates, each skill Enabled or Disabled |
| 1 | `allAdoptionItems` | Release features tracked in the Adoption Planning hub, with status (Completed, On Roadmap, In Backlog, Will Not Do) |
| 1 | `agentMonitoring`, `AIAuditLogs` | Agent sessions and skill use by user, AI feature calls. `agentMonitoring` runs with its four parameters (one agent per query); `AIAuditLogs` needs a Feature id we have not found yet |
| 2 | `oAuth20RefreshTokenDataSource` | One row per refresh token: "Refresh Token belonging to *account* for *API client*". That row is the delegation |
| 2 | `allSystemAccountSignons` (filter `workdaySystemAccountSignonsInRange`) | Each sign-on with `authenticationType` and `requestOriginator`. `OAuth 2.0` is an API client acting as the account; `UI` with a password or SAML is the person |
| 3 | `businessProcessTransactions` | Processes a person started, with `initiatingAgent` and `initiatedOnBehalfOf` for work an agent or delegate did for them |
| 3 | `userActivity`, `processedTransactionsForRangeSystemAccountTaskAndBusinessObject` | Every request a person made, and the audit trail of tasks and classes changed. Both need parameters (time range and account); see `sources.json` |

What we learned verifying them:

- The refresh token list is the clearest evidence of delegated agents: it names the person and the client, and says whether the token ever expires.
  Workday's own internal clients (names ending "Internal Client", such as the recruiting candidate client) are separated out.
- Our own map MCP and the migration pipeline show up exactly like a customer's AI agent would: OAuth refresh tokens per person, then a stream of
  `OAuth 2.0` sign-ons with originator `Internal` (REST and WQL) or `Web Services` (SOAP), between that person's own browser sign-ons.
- `allSystemAccountSignons` returns a WQL error without its data source filter. The REST call `wql/v1/dataSources/{id}/dataSourceFilters`
  lists a source's filters. `wql/v1/dataSources/{id}` lists its `requiredParameters`; a WQL error almost always means one is missing,
  not a missing security domain. Pass them as `FROM src (param = "value", ...)`.
- `userActivity` is very noisy: most rows are page and API plumbing. The timeline lists WRITE rows one by one and folds the rest into one
  event per session. In the audit trail, never select `instancesUpdated` without a narrow filter: one row can list hundreds of instances.
- The audit trail records "Submit OAuth 2.0 Consent (Web Service)" when a person lets an API client act as them.
- `businessProcessTransactions` only returns `initiator` for rows the account may see, so a count without a filter is not "nobody".
- Sign-on history ages out, so it has to be captured daily. The daily capture thread stores it in the private store; this module reads it.

## Running it

```
python -m activity.build activity/fixtures/synthetic_capture.json --out /tmp/activity   # sample, made-up data
python -m activity.build <private capture.json> --out <private folder>                  # real capture
python -m activity.build <private store> --out <private folder>                         # daily ledger (ACT-003)
```

To view it next to the other local pages, run `ACTIVITY_SOURCE=<private store or capture.json> npm run local` and open
http://localhost:4000/private/activity. The local viewer rebuilds the page on each load into a temp folder. It binds to
127.0.0.1 only, and `pipeline/publish.json` names nothing under activity/, so the page never reaches the public site (ACT-005).

Given a folder, `activity/ledger.py` reads the tenant timeline's daily snapshots (`<store>/daily/snapshots/*/`): event sources are
merged across days without duplicates, configuration sources come from the newest snapshot, and a refresh token that disappears
between snapshots becomes an "access removed" event on that person's timeline.

Writes `model.json` and `activity.html` (one self-contained page on the shared design system, insight first).
`build.py` refuses to write a real capture's output inside the repo (SEC-003): per-person data stays in the private store.
Tests: `python -m pytest -q tests/test_activity.py`.

## Not done yet

See the ACT items in the backlog: unblock the four sources (a security domain on the capture account, like the SOAP domains added on 2026-12-02),
read the daily ledger instead of one capture, add the page to the private local viewer, and add agent and delegation checks to tenant health.
