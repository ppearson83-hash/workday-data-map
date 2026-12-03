# People-side rules in the HR dry run (HR-019)

The assessment finds managers of one, teams with no manager, pay far from the midpoint, new hires above incumbents
and impossible dates after they happen. The target system's Hire and Change Job dry run (`hr_event`, core migration
0026) now runs the same checks on the proposed after-state, so they can be stopped before they are created.

- `rules.json` is the one rule format shared with the assessment: rule id, catalogue check (`check_ref`, in
  `kb/library/assessment/checks.csv`), the assessment check whose thresholds it uses, the events it applies to,
  severity, params (each naming its source) and what was found, why it matters and what to do.
- `build_rules_sql.py` resolves every param (from the assessment pack and benchmark library, or from the
  catalogue's threshold text) and writes `blueprint/core/policy/people_rules.sql`; `blueprint/core/migrate.sh` loads
  it into `hr_people_rule` on every run. `--check` fails when the committed file is out of date.
- Core migration 0045 evaluates the rules (`hr_people_warnings`) inside `hr_event_plan`, so the dry run, the
  approver's task and the approved event all carry them. Only severity `error` blocks; a submit past a warning needs a
  reason, which the event records with the warning ids.
- A pay rule never puts another person's pay in its message. Figures go under `figures`, and only for a reader who
  may read every row behind them. A rule that needs data the reader may not see (another person's pay, a date of
  birth) is not evaluated for them: they always get the same `info` note (`withheld: true`) naming someone who can
  see it, so re-running a dry run with other figures tells them nothing. That person gets the real result.
  A rehire by someone who may not read the earlier employment is blocked whatever its dates, and the team rules
  count on today for a caller who may not read everyone they count, for the same reason.

| Rule | Check | Threshold from |
|---|---|---|
| Manager would have one direct report | ORG-01 | catalogue ("1 = manager of one") |
| Manager would pass the wide span | ORG-01 | ASM-ORG-03 (15) |
| Team has no manager in its own seat | ORG-03 | none |
| Old team left with nobody | ORG-03 | none |
| Manager seat vacated by the move | ORG-05 | none |
| Old team's vacancy share | ORG-05 | catalogue (15%) |
| Job profile incomplete | JA-01 | none (HR-017's list) |
| Compa-ratio outside the band | RW-03 | ASM-RW-01 (0.8 and 1.2) |
| Hire above the incumbents' median | RW-04 | ASM-RW-04 (recent_years 2) |
| Paid at or above the manager | RW-04 | none (ASM-RW-03's rule) |
| Rehire overlapping the earlier employment (error) | DQ-01 | none |
| Under the minimum age at hire | DQ-01 | ASM-DQ-02 (16) |
| Possible duplicate person | DQ-01 | none |

Tests: `tests/test_dryrun_rules.py` (ids, thresholds, the generated file) and
`blueprint/core/tests/test_people_rules_dry_run.py` (the warnings on the demo seed; needs Postgres).
First slice: Hire and Change Job. Terminate (HR-006) and the reorganisation scenario (HR-014) join when they exist;
DQ-01's "termination dated before the hire" waits for Terminate.
