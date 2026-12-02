# Proposed data_needed for ORG-01 and ORG-04 (from PSA-018)

A proposal for the people assessment (consultant-in-a-box). Nothing in consultant-in-a-box or assessment/ is changed by
PSA-018; the assessment owner decides whether to adopt it.

## Why

ORG-01 (spans) and ORG-04 (cost of management) count only line reports (`worker.span`, from Worker's Manager). In a
services firm many people run projects without line reports: they approve the time and staffing of a team every week.
Counting only line spans shows them as individual contributors, so narrow spans and the manager cost share are both
misread. Project span is the missing half. Its definition is [definition.txt](definition.txt).

## Proposed fields on the `worker` extract

| Field | Meaning | How to read it from Workday |
|---|---|---|
| `project_span` | distinct people, other than the worker, on at least one active project the worker manages on the extract date | steps 2-14 of [read_path.csv](read_path.csv) |
| `projects_managed` | active projects where the worker holds the Project Manager role | steps 2-6 and 13 |
| `combined_span` | distinct union of direct reports and project members | `span` plus `project_span`, less overlap |

`span` stays as it is (step 1: Worker's Manager).

## Proposed use in the checks

- **ORG-01 / ASM-ORG-01..03:** report narrow and wide spans on `span` as now, and add a variant on `combined_span`,
  so a project manager with 0 line reports and 14 members is not read as an individual contributor.
- **ORG-04 / ASM-ORG-05:** count a worker as a manager when `combined_span > 0`, and show the line-only figure beside it.

## Known answer to test with

On the PSA demo seed (`blueprint/psa/seed.sh`), as of 2026-11-25, person 55 has `span` 5, `project_span` 14,
`projects_managed` 4 (internal INT-001 is left out) and `combined_span` 17 (`psa.project_span('2026-11-25')`).
