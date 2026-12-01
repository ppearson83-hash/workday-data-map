# Tenant Health Score

One number from 300 to 850 for each extract of the health checks, read like a credit score: higher is healthier,
it moves when findings are fixed or appear, and every movement comes with the reasons. Reference implementation:
`backlog/health/score.py` (stdlib), tests in `tests/test_health_score.py`.

## Inputs

- **Catalogue**: the checks in `backlog/health/checks.json`, each with a pillar (`data`, `config`, `integration`)
  and a severity 1 to 5. The catalogue is versioned; a score always names the catalogue and scoring version it used.
- **Snapshot** (one extract): for every check, a status `green`, `amber`, `red`, `error` (the query failed) or
  `skipped` (no consent or no data source), plus the evidence the check stored (population count, failing ids,
  query text hash, timestamp). Snapshots live in the private snapshot store (ASM-005), never on the public site (SEC-003).

## How the number is made

1. **Check credit**: green 1, amber 0.5, red 0. `error` and `skipped` earn nothing and cost nothing; they lower coverage.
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
8. **Thin file**: coverage = sum over pillars of (pillar weight x share of that pillar's severity weight that ran),
   divided by the weights of the pillars that have any checks. Below 60% the extract is "Not scored". Coverage is
   always shown next to the score.

| Band | Score |
|---|---|
| Exceptional | 800 to 850 |
| Very good | 740 to 799 |
| Good | 670 to 739 |
| Fair | 580 to 669 |
| Poor | 300 to 579 |

## Over time

- Each extract is stored as one snapshot row set: `runs(run_id, tenant_ref, extracted_at, catalogue_version,
  scoring_version)`, `results(run_id, check_id, status, metric, population, evidence_hash, query_hash)` and
  `scores(run_id, scope, score, coverage, cap)` where scope is `overall` or a pillar. That is the time series the
  trend chart reads.
- **Like for like**: when the catalogue or the scoring rules change, earlier runs are re-scored from their stored
  results under the new version (a restatement), so a new check never shows up as a fall in health. The chart
  marks the restatement.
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
- Weights and thresholds are data, so they can be tuned per customer and versioned (see ASM-007).

## Open points for the owner

- Pillar weights (40/35/25) and the cap levels are a first proposal.
- Whether amber should earn partial credit proportional to the metric rather than a flat 0.5.
