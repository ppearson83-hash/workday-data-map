# Module usage and API forecast (USE)

Four questions about a customer's Workday, answered from data Workday already keeps:

1. **What do they have, and what do they use?** A heat map of every functional area (switched on or off) against business process events per month for 24 months.
2. **Where could they save money or get value they already pay for?** Proposals with what we found, why it matters, what to do, and an honest value range.
3. **How much work is done by people, automation and agents?** Base use against AI use.
4. **How many API calls will they make next year?** Integration runs and API sign-ons per month, Workday's own API Activity Report when it has data, and a 12-month forecast with a range, seasonality and confidence, compared with the yearly allowance.

## Sources

Every source is a WQL data source in [sources.json](sources.json), run live against the demo tenant on 2026-12-02 (read only, capture runs
46854779358, 46858441839 and 46860056579). What we learned:

- **Workday meters API calls itself.** `PCCActivityMonthlyTotalAPICount` ("API Activity Report - Monthly API Trends") returns total API requests per month for the customer's billing ID, from July 2026, rolling 12 months. `APIActivityReport_Top10APINames`, `...Top10APIRequests` and `...Top10IPAddresses` show where they come from. The demo tenant has no rows (no billing ID), so the module only converts its forecast to calls once the report has at least one month.
- **Workday also measures feature adoption.** `allAppUsageMetricsForDataSource` defines 393 "Workday Usage Metrics" ("Uses credit card integration", "Uses succession planning"...). Their monthly values come from `workdayUsageMetrics (metricDate = ...)`, which was empty for every month of 2026 in the demo; production tenants are filled by Workday.
- **Switched on is not the same as paid for.** `allFunctionalAreas` gives `functionalAreaIsEnabled` (84 on, 32 suspended in the demo). Some platform areas are on for everyone, so an idle area is a question for the order form, not a finding on its own.
- **Process history goes back to go-live.** `businessProcessTransactions` returned 59,675 events back to 2023 with a narrow field list (all 370 fields timed out). `Integration Process Event` is one of its types, which gives a 3-year history of integration runs: enough for seasonality.
- **Sign-on history is short** (back to May 2026 in the demo), agent sessions keep 30 days and report runs 6 months, so the daily snapshot ([timeline](../timeline/README.md), PR #154) keeps them.

## How the forecast works

`model.forecast()`: a seasonal index per calendar month (median ratio to the centred 12-month mean; needs 24 months), a linear trend on the
last 12 de-seasonalised months, and an 80% range from monthly noise plus trend error, never narrower than 10% (24+ months), 20% (12-23) or
35% (less). A fall of more than 70% in the last six months is called out and the forecast starts from the recent level only.

API calls: with 12+ months of the API Activity Report, the report is forecast directly. With fewer, the integration-run forecast is
converted with the calls per run seen in the shared months (shape from the long history, level from Workday's metered number), and the
range widens by how much that ratio moves. Without the report, calls are not estimated.

The allowance bands (2.5M to 6.5M calls a year by headcount) and the overage rate (60 Flex Credits per 10,000 calls) come from third-party
sources, not Workday's rate card, so they are marked third-party and left out of money totals. Check the customer's order form.

## Value rules

[levers.json](levers.json) is versioned. Like the assessment's cost rules, each value says its basis: `contract` (order-form prices passed
with `--prices`) counts in the total; `heuristic` (time saved, using minutes per event and cost per hour you should replace) and
`third_party` (API credits) are shown but left out. No proposal is expressed as people to remove.

## Running it

```
python -m usage.collect <bulk run dirs or daily snapshot dirs...> --out <private>/capture.json   # assemble from the private store
python -m usage.build <private>/capture.json --out <private dir> [--prices prices.json] [--headcount N]
python -m usage.synthetic && python -m usage.build usage/fixtures/synthetic_capture.json --out /tmp/usage   # made-up sample
```

Writes `model.json`, `usage.html` and `renewal.html` (design system, insight first). Real output is refused inside the repo (SEC-003).
Tests: `python -m pytest -q tests/test_usage.py` (synthetic data only).

## Flex Credits (USE-009)

Workday publishes its Flex Credits rate card as a PDF marked confidential
(https://www.workday.com/content/dam/web/en-us/documents/legal/flex-credits-rate-card-v262.pdf, v262), so its figures are not kept
in this public repo. A transcription lives in the private project store and is passed in with `--ratecard` (or `USAGE_RATECARD`).
Without it, [ratecard.example.json](ratecard.example.json) is used: illustrative numbers, not Workday's, and the page says so.
Price per credit, pool size and API allowance come from the customer's order form in a private contract file:

```
{"pool_credits": 20000, "api_allowance_calls": 2500000, "price_per_credit": 1.0, "currency": "USD", "agent_meters": {"<agent name>": "<meter id>"}}
python -m usage.build <capture.json> --out <private dir> --contract <private contract.json> --ratecard <private ratecard.json>
```

`build.py` refuses to write into the repo whenever a contract, prices, headcount or rate card is given.
`credits.plan()` charges forecast API calls only after the yearly allowance is used up, prices each agent at its meter (flat from the last
3 months of sessions or agent-started processes, +-50%, a heuristic until Workday's consumption figures are captured), and draws the
cumulative burn-down against the pool with the run-out month and alerts at 50%, 80% and 100%. Agents with no meter on the card are listed.

## Is this agent worth it (USE-010)

`worth.assess()` (section 5 of the page) takes each agent with a meter on the loaded rate card, finds the processes it could work on
(by a word in its name, `agent_worth.agent_processes` in [levers.json](levers.json)), and compares the yearly credits for 20-60% of
those processes' people-started events with the time that work costs now (`time_value`). With a price per credit in the contract it
gives a verdict per event (take-up cancels out): worth it, not worth it, or depends. Without one it shows credits per hour saved. All of it is heuristic: replace the
take-up and minutes with a pilot's numbers.

## API diet (USE-011)

`apidiet.assess()` (section 6) shares next year's forecast calls out over integrations by their runs in the last 12 months (Workday's
top 10 API list is shown alongside) and prices each fix as the drop in charged credits, with the allowance taken off first.
Fixes (`api_diet` in [levers.json](levers.json), heuristic): integrations whose runs fail often (each failure assumed rerun once) and
integrations that run at least daily (change-only or event-driven loads save 50-90% of their calls). Fixes on the same integration
overlap, so they are not added up.

## Daily snapshots (USE-006)

Workday ages out sign-ons and agent sessions (30 days to 6 months) and keeps the API Activity Report for 12 months. The tenant timeline
takes a snapshot every day (timeline/README.md), so the usage capture keeps growing past Workday's retention:

```
python -m usage.collect <bulk run dirs> --snapshots <store>/daily/snapshots --out <private capture.json>
```

Snapshots overlap by design (26-hour windows). Folders merge oldest capture first. Event sources are unioned on their key (workdayID, or time + account +
authentication + originator for sign-ons, counting same-second repeats), later values win field by field so an event's status moves on, and fields only a fuller bulk read has are kept. Rolling sources
(the API Activity Report, WQL usage, agent sessions by day) keep the latest snapshot per period. The daily `bp_events` snapshot has no
business process type, so its new events count in the person / automatic / agent split but not in the module heat map until a bulk read adds the type.

## Daily credit meter (USE-013)

`meter.daily()` (section 7) turns the daily snapshots into credits per day for the last 90 days: agent sessions at each agent's meter, and
integration runs (or integration process events, whichever the API forecast was calibrated on) times calls per unit at the API meter,
gross before the allowance. A day is a spike when it is at least twice the median of the 28 days before it (counting only days since the
meter started) and at least 10 credits above it (`credit_meter` in [levers.json](levers.json)). `build.py` also writes the spikes to
`credit_alerts.jsonl` in the private output folder, one row per alert in the tenant timeline ledger's shape (op `alert`, domain `usage`),
naming the meter, the source and the date filter for the rows behind it. Month-on-month change per meter is on the page.

## Heat map layers (USE-008)

Below the module heat map, extra rows on the same months, each naming its source and how long Workday keeps it:
people signing in (distinct accounts from sign-ons, API sign-ons left out), report runs and distinct reports run (indexedReportRunHistory,
about 6 months in Workday, so capture it monthly), and per area the number of Workday Usage Metrics in use when the tenant has values.
Read report runs with one query of the needed fields (capture/requests/0012-usage-report-runs.json): an all-fields read splits this
source into column chunks with no workdayID to join them on.

## Order form prices (USE-007)

`--prices` takes the customer's order form (private, so the output must go to the private store):

```json
{"currency": "USD", "lines": [{"sku": "Workday Expenses", "annual_price": 15000}, {"sku": "Custom pack", "annual_price": 5000, "areas": ["Expenses"]}]}
```

[sku_areas.json](sku_areas.json) (versioned) maps each line to the functional areas it switches on; a line's own `areas` list wins. A line
counts in the total only when none of its areas is in use, because part of a line cannot be dropped: all idle (or with no process types)
prices the idle-modules proposal, any falling and none in use prices the falling-areas proposal. Lines with no mapping are listed in
section 8 and not priced. The older shape, functional area to yearly price, still works. A line that is not an object, has no price or a negative price, or whose `areas` is not a list of names stops the build with an error. Country payroll lines map to their country area only; the shared Core Payroll area is its own `Workday Payroll` line, so one unused country is not hidden by another that runs. [orderform.example.json](orderform.example.json)
is made up (`"illustrative": true`); figures from it carry basis `illustrative` and an Illustrative prices badge.

## Renewal pack (USE-012)

`build.py` also writes `renewal.html`: one page for the renewal conversation. It lists order-form lines with no activity and lines that
are falling (USE-007; by functional area and unpriced when no order form is given), and recommends a Flex Credit pool from the 12-month
credit forecast (USE-009). The recommendation always names its case and range: by default it is sized for the high end of the 80% range,
rounded up to blocks of 1,000 credits (`renewal` in [levers.json](levers.json)), and compared with the current pool and the contract price
when those are given. Agents whose credits cost more than the time they save are named.
