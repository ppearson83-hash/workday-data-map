# Pay equity as a sealed job (SEC-021)

Pay equity needs each person's gender, rating and pay, so the rule that walls special-category data off from the
tooling (SEC-010) cannot apply to it. This is the one written exception, and the conditions it runs under.
`sealed_run.py` holds them in code, and `security/tests/test_sealed_run.py` tests each one on the synthetic tenant
(ASM-001).

## Exception to SEC-010

| | |
|---|---|
| **Fields** | `worker.gender`, `worker.reporting_gender`, `worker.rating_most_recent`, `position.total_base_pay_annualized_amount`, `position.fte`, and the grouping fields the checks control for: `position.compensation_grade`, `position.job_profile`, `position.location`, `position.earliest_hire_date`, `position.time_in_position`, `position.compensation_range_minimum`/`maximum`, `job_profile.compensation_grade`, `job_profile.job_family`, `job_profile.job_level`, `worker.cost_center`, `worker.job_profile` (the Pay equity pack and DQ-02 of the check catalogue, `python3 security/pull_gate/pull_plan.py "Pay equity" DQ-02 --json`) |
| **Checks** | PE-01 unadjusted gap, PE-02 category gaps and the adjusted gap, PE-03 equal value, PE-04 pay range transparency, PE-05 outliers to remediate, DQ-02 workers missing gender |
| **Purpose** | The gender pay gap figures employers must publish (UK gender pay gap reporting; EU Directive 2023/970 Art. 9) and the 5% category trigger for a joint pay assessment (Art. 10), with the data gaps that stop them being reported |
| **Not covered** | Names, e-mail, date of birth, employee id or any other direct identifier; bank, government id and health data; any use other than this pack |

PE-05 (outliers to remediate) names people by nature, so it is not part of the sealed run. It runs only in the
customer's own environment, with the customer's key, and its output goes to the customer's HR role alone.

## The conditions

1. **Pseudonymous rows in.** `seal` keeps only the engine's columns and replaces the worker and manager ids with an
   HMAC-SHA256 under a person key the customer supplies for the run (`WDMAP_PERSON_KEY`) and keeps. We never store
   it. A test fails if a direct identifier is added to the pack's `data_needed`.
2. **A short-lived private store.** The sealed rows sit in a 0700 folder inside the private snapshot store (outside
   any repository; `assessment/snapshots/store.py`) only while the engine runs. They are overwritten and deleted
   when the run ends, whether it succeeded or failed, and a row store left by a killed run is removed at the start
   of the next one. The run record holds the purge check and its time (`row_store.checked_at`,
   `present_after_purge: false`).
3. **Suppressed aggregates out.** Only `aggregate` and `organisation` checks run, and no per-person evidence is kept.
   A group under the cohort minimum (5) stops the run. `results.json` and `run_record.json` are filed in the store.
4. **Differencing blocked.** Each released run adds its aggregates (cell sizes and populations, never people) to a
   ledger per customer and pack. On a rerun:
   - a changed parameter (a threshold) is refused;
   - a population that differs by 1 to 4 people has its population-level figures withheld (shown as not
     assessable, `withheld: true`);
   - a cell whose size, women or men differ by 1 to 4 is merged into the suppressed count.
5. **Nothing row-level left behind.** `scan_row_values` looks for any worker id, person hash or individual pay in
   the store, the logs and the rendered findings (what a model is shown). The test runs it after a seeded run and
   expects nothing.

**DQ-02.** The consultant gets the count of workers missing gender (`missing_gender(rows, 'consultant')`). Only
the customer's HR role gets the list, as person hashes that it turns back into its own worker ids with the key it
holds (`resolve`).

**Limits.** The ledger compares sizes, not membership: a rerun where one person leaves a cell and another joins
it keeps every size the same and is not caught. Keep reruns of the sealed pack to the reporting cycle (ASM-012) and
not ad hoc. Pack changes go through review like code, as the engine notes.

```
WDMAP_PERSON_KEY=... python3 security/sealed_run/sealed_run.py run extract.tsv 2026-12-01 --store ~/wdmap-private --ledger acme-pay-equity
```
