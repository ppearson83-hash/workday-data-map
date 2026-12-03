# blueprint/core

The shared core schema (HR-001): person, organisation, company, employment, the bitemporal assignment, the event log, processes and the outbox. HR, Finance and PSA load on top of it.

- `design.md`: every shared table with its owner area, the rules, and what each area does next.
- `migrations/`: the canonical definition, applied in order by `migrate.sh`.
- `seed.sh`, `seed/`: a fictional demo organisation (209 people in a clean tree, plus 25 in the awkward cases below) and its expected row counts. On a database seeded before HR-023, `seed.sh` adds only the awkward cases.
- Deploying: run `migrate.sh`, then on Supabase `supabase/setup.sql` (API role grants, no temporary objects). On any other Postgres, also take the right to create temporary objects from everyone but the owner, as setup.sql does (SEC-049): `revoke temporary on database <db> from public, core_app;`. A role that can create objects in `pg_temp` can try to shadow core objects; PSA's migrations do this too, but a core-only database needs it from the operator.
- `tests/`: migrations, seed, constraint and as-of tests (`PGHOST=... python -m pytest blueprint/core/tests -q`).

CI: `.github/workflows/blueprint-schemas.yml` migrates twice, seeds and runs the tests in its `core` job; its `check` job, in parallel, runs the collision check with the core as a fourth area.

## The awkward cases in the seed (HR-023)

The 209 base people are all active, full time, one job each, in teams of seven. Queries pass on that shape whether or not they are right, so the seed also carries named cases, in a division of their own (`SUP-042`, people `P-000210` to `P-000234`), so no base team changes:

| Case | Carried by | One expected answer |
|---|---|---|
| Leaver | `P-000220` | Employed on 2026-08-31, not on 2026-09-01 |
| Rehire with an earlier original hire date | `P-000221` (`W00301`, then `W00221`) | Hired 2025-02-03, original hire date 2019-04-01; not employed on 2023-06-30 |
| Two employments at once | `P-000222` (`W00222`, `W00302`) | 1 person, 2 employments, 1.00 FTE, two different approvers |
| Part-time | `P-000223` | 0.60 FTE |
| Term-time | `P-000224` | 0.75 FTE, time type `term_time` |
| Long leave | `P-000225` | On leave from 2026-07-06; still in headcount and FTE |
| Pre-hire who has not started | `P-000226` | Status `pre_hire`, starts 2099-01-05; not in headcount |
| Future-dated transfer | `P-000231` | Team `SUP-048` until 2099-01-31, `SUP-047` from 2099-02-01 |
| Retro-dated correction | `P-000227` | FTE on 2026-05-31 is 0.80 as known now, 1.00 as known on 2026-06-01 |
| Vacant manager seat | `SUP-044` (`POS-000303`) | Approver is the department head `P-000211`, reason `vacant` |
| Manager of one | `P-000212` (`SUP-045`) | Approves for `P-000213`, their only report |
| Project manager who is not the line manager | `P-000232` on `PRJ-AURORA` | Line manager `P-000230` approves; project manager `P-000218` does not |
| Manager on leave with a dated delegation | `P-000214` (`SUP-046`), delegate `P-000212` | New requests go to `P-000211` (reason `vacant`, normal assignee `P-000214`); a task already waiting for `P-000214` can be decided by `P-000212` from 2026-10-05 to 2027-01-29 and not outside |
| Changes manager mid-month | `P-000217` | Approver `P-000218` on 2026-10-14, `P-000230` on 2026-10-15 |
| Small team (fewer than 5) | `SUP-049` | 4 people: figures for this team alone are suppressed |

Headcount is 233 on 2026-06-30 and 232 on 2026-11-30 (FTE 232.15 and 231.15), against 234 person rows and 236 employment rows.

`seed/cases.json` is the full list: every case, the ids of the person or org unit that carries it, the story, and each question with its written answer, the SQL that asks it and the value expected. `tests/test_seed_cases.py` runs all of it, has one named test per manager case, and seeds a second database to prove the counts and ids are the same on every run. Dates are fixed (past dates before 2026-12-01, future dates in 2099), so no answer depends on the day the seed is run.

**PSA-001 and AI-014: extend this seed, do not build another.** PSA workers, projects and timesheets and the AI evaluation questions should point at these people and cases, so one set of awkward data is tested everywhere.

- Add rows in the HR-023 section of `seed/seed.sql`, with ids from `pg_temp.uid(label, n)`: the next free numbers are person 235, supervisory org 50 and extra employment or position 306. Use fixed dates.
- Add the case and its expected answers to `seed/cases.json`, add its key to `REQUIRED` in `tests/test_seed_cases.py`, and update `seed/expected_counts.csv` and the totals in `cases.json` if headcount or FTE moves.
- Do not change people 1 to 209 or the cases already listed: other areas' tests name them.
- The cases need every core migration (status history from `0014`, delegation from `0020`). A test that seeds an older schema loads the base people only, with `seed_base_only()` in `tests/test_core.py`.

