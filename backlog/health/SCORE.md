# Tenant Health Score

One number from 300 to 850 for each extract of the health checks, read like a credit score: higher is healthier,
it moves when findings are fixed or appear, and every movement comes with the reasons. Implementations:
`backlog/health/score.py` (stdlib) and its JavaScript twin `health/score.mjs` (what the `/health` function runs). Both
score the shared cases in `tests/fixtures/health/score_cases.json` (`tests/test_health_score.py`,
`mcp/test/score.test.js`) and must give the checked-in expected outputs exactly.

The score is a diagnostic of the checks that ran. It is not an audit opinion. Every score output carries that
sentence (`disclaimer`).

A third implementation shares the arithmetic but not the job: `health/whatif.mjs` `simScore()` re-scores a set of
statuses on its own (no framework table, no not-tested list), so the private `/health` page can move the score in the
browser as a what-if is ticked, and the server can score a long trend cheaply. It is held to `score()`'s exact numbers
by `mcp/test/score.test.js` over the same fixture cases.

## Inputs

- **Catalogue**: the checks in `backlog/health/checks.json`, each with a pillar (`data`, `config`, `integration`),
  a severity 1 to 5, a `domain` and the `frameworks` it evidences. The catalogue is versioned (`catalogue_version`).
  CI (`pipeline/health_govern.py`, TH-016) fails any change to it that does not raise the version, so a changed
  catalogue always restates earlier runs (see Over time); ids are never removed or reused, only retired.
- **Scoring config**: `health/scoring.json`, versioned (`scoring_version`). Every number below (pillar weights,
  severity weights, the amber credit, repeat weight, minimum coverage, caps, bands) is read from it, so changing the
  file changes the score without editing code. A score always names the catalogue and scoring version it used.
- **Parameter set** (per run): `{materiality: {overall, per_company: {company: amount}}, currency, set_by, set_at}`.
  Stored on every run record.
- **Snapshot** (one extract): for every check, a status `green`, `amber`, `red`, `error` (the query failed) or
  `skipped` (no consent or no data source), plus the evidence the check stored (population count, failing ids,
  query text hash, timestamp). Snapshots live in the private snapshot store (ASM-005), never on the public site (SEC-003).

## How the number is made

1. **Check credit**: green 1, amber 0.5, red 0. `error`, `skipped` and a check with no result are **not tested**:
   they earn nothing and lower coverage, and a not-tested severity-5 check caps the score (step 7).
2. **Check weight** grows steeply with severity: 1, 2, 4, 7, 10 for severity 1 to 5, so one audit-grade finding
   outweighs several cosmetic ones.
3. **Repeat findings**: a check that is red in 3 or more consecutive extracts weighs 1.5 times as much. Auditors
   treat a repeat finding as worse than a new one, and the score should too.
4. **Pillar health** = weighted share of credit earned among the checks that ran.
5. **Overall health** = pillar health weighted config 40%, data 35%, integration 25% (configuration problems
   cause data problems, so config leads). Pillars with nothing scored drop out and the others are re-weighted.
6. **Scale**: score = 300 + 550 x overall health. Each pillar also gets its own 300 to 850 sub-score.
7. **Caps (derogatory marks)**: any open severity-5 red (for example a live SoD conflict on payments, or a
   terminated worker still holding an admin role) caps the score at 669, three or more cap it at 579, whatever
   the average says. A tenant with an open material weakness cannot look "Good".
   **Not tested caps too**: a severity-5 check that was skipped, errored or has no result caps the score at 669, so
   skipping the critical checks can never produce "Good" or better. The output lists every not-tested check with its
   reason (`not_tested`), and names the ones that cap (`not_tested_cap_by`; reds are in `capped_by`). The lowest
   applicable cap wins.
8. **Thin file**: coverage = sum over pillars of (pillar weight x share of that pillar's severity weight that ran),
   divided by the weights of the pillars that have any checks. Below 60% the extract is "Not scored": the band says
   so, coverage is given, and `score`, `uncapped` and the pillar scores are null, never a number. Coverage is always
   shown next to the score.

| Band | Score |
|---|---|
| Exceptional | 800 to 850 |
| Very good | 740 to 799 |
| Good | 670 to 739 |
| Fair | 580 to 669 |
| Poor | 300 to 579 |

## What comes with the number

- **Per-framework table** (`frameworks`): for each framework family (SOX 404, SOC 1, SOC 2, PCAOB, COSO, ISO 27001,
  GDPR, Other) the checks mapped to it and how many were tested, passed (green), amber, failed (red) and not tested.
  A check counts once in every family one of its `frameworks` entries starts with; families are in the config.
- **People and payroll checks not run** (`not_run.line`): one line naming the checks in the people (`hr_compliance`)
  and payroll domains that were skipped, errored or absent, for example "People and payroll checks not run: Payroll:
  HC-D-030, HC-D-031." or "...: none."
- **Disclaimer**: the fixed sentence above.

## Over time

- Each extract is one **run record** (`run_record`): `run_id`, `extracted_at`, `catalogue_version`,
  `scoring_version`, `parameter_set`, the stored `results`, the `score` output, and `restated: false`. Records are
  plain JSON; where they are kept (the hash-chained ledger) is TH-011.
- **Like for like**: when the catalogue, the scoring config or the parameter set changes, earlier runs are re-scored
  from their stored results (`restate`). That writes a **new** record marked `restated: true`, with `restates`
  saying which catalogue version, scoring version and parameter set the original was scored under, and
  `restated_at`. The original record is never changed. A check added by the new catalogue shows up as not tested in
  the restated run, not as a red. The chart marks the restatement.
- **No comparison across parameter sets**: `explain_runs` refuses (`NotComparable`) to compare two records whose
  parameter sets differ in materiality or currency (who set it and when do not count), or that were scored under
  different catalogue or scoring versions, until one is restated under the other's. Restating under a new parameter
  set re-scores the stored statuses; a check whose own threshold depends on materiality needs a re-run to change
  status, which is the runner's job, not the score's.
- **What moved the score** (`explain`): the per-check points gained or lost between two extracts, sorted by size,
  plus notes when a cap was set or lifted or when coverage changed. Example: "+38 Integration events failing
  (red to green), +21 Terminated workers holding roles (amber to green), -12 Unreconciled accounts (green to red);
  cap at 669 lifted because CISO-HC-03 is no longer red".
- **Reason codes**: the four checks costing the most points right now, like the reasons printed on a credit report.

## Why these choices

- A 300 to 850 scale is familiar to boards and audit committees, and the bands give a plain-language label.
- Caps keep the number honest: averaging can hide one critical failure among fifty passes.
- Separating `error` from `red` stops a broken connector from looking like a bad tenant, and coverage makes the
  gap visible instead.
- Weights and thresholds are data (`health/scoring.json`), so they can be tuned per customer and versioned (see ASM-007).
- A check that did not run is not a pass. Counting it only against coverage let a run skip every severity-5 check
  and still read "Exceptional"; the not-tested cap closes that.

## Open points for the owner

- Pillar weights (40/35/25) and the cap levels are a first proposal.

## Decided

- The not-tested cap has one level for now: 669 from the first untested severity-5 check, however many there are.
  A lower level for several (as three reds have) would be a config change (`caps.not_tested`).
- The live page scores only the checks a pack can run. Severity-5 checks no pack runs yet do not cap; the page lists
  them as "Critical checks we can't run yet" (`catalogue_reach.top_severity_not_runnable`) so the score is not read
  as covering them. Scoring them as not tested would cap every run at 669 until packs cover them.
- Parameter sets are API-only for now: `/health/score` accepts `parameters`, but the page has no form to set them, so
  live runs carry `parameter_set: null`. A parameter set holds at most 200 per-company entries with names up to 64
  characters, to keep scoring inside the Worker's CPU budget.
- Whether amber should earn partial credit proportional to the metric rather than a flat 0.5.
