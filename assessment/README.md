# People-side assessment engine

First slice of the "consultant in a box" (backlog ASM-001, ASM-002, ASM-019, ASM-003). It runs the checks a reward or org design consultancy would run in a diagnostic, straight from one extract, and says which threshold each finding uses and why.

## Run it

```sh
python3 assessment/engine.py assessment/packs/people.json extract.tsv 2026-12-01 > results.json
python3 assessment/report.py results.json > report.md          # insights first, then each check
python3 assessment/report_html.py results.json > report.html  # same, with charts (self-contained page)
python3 -m pytest tests/test_assessment.py     # seeded synthetic tenant, privacy rules
```

Stdlib only (SQLite in memory). Keep real extracts and results out of this repo and off the public site.

## Fix plans (ASM-008)

```sh
python3 assessment/fixplan/plan.py results.json > plans.md                 # or --format html / json
python3 assessment/pricing/price.py results.json extract.tsv > pricing.md  # yearly cost range and verdict per finding (ASM-022)
python3 assessment/boardpack/pack.py results.json extract.tsv sheets --today 2026-12-03 > pack.md  # maturity 0-4 per pack and a board pack built only from findings, refused until team sheets are issued (ASM-010)
```

For every red or amber people-side finding, a plan names what to change and how. Each step is one row of the map chain (`data/chain.parquet`), so it gives the table it changes, the business process and API operation that carry the change, the security domains on that table, and the groups the map says may start it (never the manager by default). A step resting on an inferred link says which link. Templates are in `assessment/fixplan/fixes.json`. The builder refuses a template that points at a termination, a job change, an individual pay change or another per-person process or operation, or at a process the map does not have; pay findings go through the compensation review cycle, and self-service steps are limited to the worker. Org design plans stop at the organisation and carry the consultation duty where headcount reduction is implied. Plans copy only the finding's id, status and metric, never worker data. `sample/plans.md` and `sample/plans.html` are the plans for the synthetic tenant; each step's SQL runs in the explorer's SQL tab.

## Extract schema

One row per worker, tab separated: `id manager org mlevel profile family is_manager grade grade_profile compa_ratio penetration base_pay fte gender hire_date location rating`. `base_pay_usd` is accepted as `base_pay`. The engine derives `span`, `layer`, `top`, `female` and `pay_fte`. On a Workday tenant the fields come from the WQL data source `allWorkers` (see the Workday field aliases in LESSONS.md).

## Every finding explains itself

Each check carries `why_it_matters` (business impact) and `fix_hint` (what to do); the tests fail if either is missing. Both reports open with the key insights (reds first), then a scorecard by area, then a card per check with a gauge of the metric against its green and amber thresholds. `sample/` holds both reports for the synthetic tenant.

## Packs

A pack is JSON. Each check has `id`, `pack`, `title`, `catalogue_ref` (row in the consultant-in-a-box catalogue), `output_level`, `basis {type, source}`, `green_max`, `amber_max`, `fix_hint`, and either:

- `metric_sql` returning one row with `metric` and `population`, plus optional `detail_sql` (group rows; include `n` so small groups are suppressed) and `evidence_sql` (first column = worker id, hashed), or
- `builtin` + `params` for checks that need more than SQL: `headline_gap`, `category_gaps` (EU 2023/970 5% trigger by category), `adjusted_gap` (OLS on log pay per FTE with one-hot controls), `new_hire_premium`.

`basis.type` is `benchmark`, `regulation` or `heuristic`. Heuristics are defaults to tune per customer.

### Data quality and configuration (`packs/data_config.json`, TH-010)

Duplicate people and impossible dates (ASM-DQ-02, ASM-DQ-03, catalogue DQ-01), active workers on inactive objects
(ASM-DQ-04, DQ-04) and deprecated fields in reports and interfaces (ASM-CFG-01, ASM-CFG-02, PLT-02). They read the
extra tables `worker_record` (one row per employment record; `person_key` is a keyed hash of legal name and date of
birth, never the name or date), `assignment`, `org_object` and `report_field`; `needs` names them. The health
catalogue runs these rules as they are through `health/dataconfig` (see `health/README.md`).

## Privacy (enforced in the engine)

- `organisation` and `aggregate` results show group rows only; groups under 5 people are dropped and counted in `suppressed_groups`.
- `restricted` results add keyed (HMAC-SHA256, per-run random salt unless one is passed) truncated worker ids, never names or pay.
- Non-restricted detail rows must carry `n` (group size) or a `measure`/`field` label, and may not carry id, pay or rating columns; otherwise the check is refused.
- Gender gaps need at least 5 women and 5 men in the group (category) or population (adjusted gap).
- No individual pay amount leaves the engine at any level.

### Privacy controls for pay equity and special-category checks (ASM-003)

- **Minimum cohort per pack.** A pack may set `"min_cohort"` (a whole number, never below 5; regulation packs often want 10). Every group rule and every pay equity builtin uses it: a category needs that many women and that many men, and so does the headline gap. A check that reads special-category data on a population under the minimum is withheld.
- **Suppression log.** `suppression_log` in the results lists every suppression by check, reason and number of groups: a small group, secondary suppression, a category short of either gender, a population under the minimum, or a differencing guard. The same lines go to the `assessment.privacy` logger. Neither ever holds a label, a value or an id.
- **Special-category fields** (`engine.SPECIAL_CATEGORY`: gender, ethnicity, religion, disability, health, sexual orientation and the rest) may group an aggregate (women and men per grade) but never describe one person. Evidence SQL that names one is refused, and so is an evidence row with such a column. `engine.for_prompt(results)` is the only shape of results that may go into a model prompt: no evidence, hashes, annotations, attribution, privacy record or special-category keys.
- **Differencing.** Pass the earlier run's results as `prior` (`run_pack(..., prior=earlier)`). Against it:
  - a check whose definition changed (a threshold, a control, the SQL) is withheld until a new reporting cycle;
  - a check whose people count moved by 1 to `min_cohort - 1` is withheld;
  - a group whose size moved that way is suppressed, and so is every group the earlier run hid (secondary suppression can shift between runs, so a hidden group stays hidden); the check's figure, which still counts those groups, is withheld, except for the category gap count, which is recounted from the categories left.
  Results carry a `privacy` record: `min_cohort`, the date compared with, and per check its definition hash, people count, the sizes of the groups it released and a short hash of each hidden group's label (never its size). A withheld check keeps the last released record, so the next run is compared with what was actually released. The sealed pay equity job (`security/sealed_run`, SEC-021) keeps its own ledger with a person digest on top of this.
- **Limits.** The guard only compares with the run it is given: keep the last released results with the snapshot, and pass them every time (a caller that leaves `prior` out gets no differencing guard). It tracks group sizes, not who is in them, so a swap that keeps every size is released (the sealed job's person digest catches that one). A move of `min_cohort` or more is released. `for_prompt` drops group rows labelled by a special-category field named in the SQL; a pack that renames such a field in a subquery is caught only in review.

## The synthetic tenant

`assessment/synthetic.py` builds about 140 workers with planted findings (managers of one, IC-level manager titles, out-of-range pay, new-hire compression, a 12% category gap, missing data) and the status each check must report. The tests fail with the check id if a rule stops catching its finding.

## Fair findings: project span, annotations and who can fix it (ASM-021)

- **Project span.** An extract may carry `project_span` (people on active customer projects the worker manages) and `combined_span` (line plus project, counted once, never estimated from the two), defined by PSA-018 in `blueprint/psa/project_span/`. When it does, ASM-ORG-01, ASM-ORG-02 and ASM-ORG-05 show project span beside line span. When it does not, they say so. The metric and thresholds stay on line span. The synthetic tenant plants a manager of one who leads 14 people on projects.
- **Annotations.** `engine.py packs/people.json extract.tsv 2026-12-01 annotations.json` takes team annotations: `[{team, kind, reason, author, date}]` (author as a role; no worker id may appear in the author or reason), where kind is `task_based`, `player_coach` or `interim`. An annotation appears next to every finding its team is counted in. It never changes a metric or a status. Every annotation, matched or not, is listed under "Annotated teams", so none can hide a finding unnoticed. See `sample/annotations.json`.
- **Who can fix it.** `attribution/roles.json` is rebuilt by `python3 assessment/attribution/build.py` from `data/chain.parquet`. It names the process that sets each field ASM-DQ-01 counts and the groups that may start it (its initiators, not the field's domain security). The board pack also refuses to run when the team sheets used different annotations from the findings. Every entry is inferred from the map, and each one says so. Gender is self-service: the worker declares it.

## Guided interview (ASM-014)

Ten questions cover what the extract cannot show: strategy, pain points, pay transparency, restructure plans, ratings, project work, the law on recording gender, recent mergers, the board's concern and data ownership. They live in `interview/questions.json`. Run `python3 assessment/interview/interview.py ask > answers.json`, then pass the file as the engine's fifth argument (`-` skips annotations): `engine.py packs/people.json extract.tsv 2026-12-01 - answers.json`.

- **Effects.** Each answer can weight a pack or a check, which moves its findings up or down the ranking, or skip checks that do not apply. For example, "no ratings" skips ASM-RW-05. Weights multiply and are capped at 3, and they never change a metric or a status. A pack with skipped checks is not scored in the board pack. The project-work weights apply only when the extract has no project span.
- **Ranking.** Key insights and the board pack are ranked by severity times weight, so a weighted amber can outrank a red. Every skipped check is listed with the answer that skipped it.
- **Storage.** The answers, the question version and a digest are stored in the results. Put `answers.json` into the private snapshot with the extract, so a rerun ranks the same way. See `sample/answers.json`.
