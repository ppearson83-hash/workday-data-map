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

Writes `model.json` and `usage.html` (design system, insight first). Real output is refused inside the repo (SEC-003).
Tests: `python -m pytest -q tests/test_usage.py` (synthetic data only).
