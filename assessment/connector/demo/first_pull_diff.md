# Tenant extract against the synthetic tenant: engine columns

Read: `SELECT workdayID, workersManager, costCenter, managementLevel, jobProfile, jobFamily, compensationGrade, compensationGradeProfile, compa_Ratio, payRangePenetration, totalBasePayAnnualizedInReportingCurrency_Amount, FTE, gender, hireDate, location, rating_MostRecent FROM allActiveEmployees` (mapping `people_wql.json`). Expected types are what `assessment/synthetic.py` gives the engine. This file holds column names, field names and types only: no value, count or name from the tenant.

## Columns that came back empty or with a different type

| Engine column | WQL field | Plan field | Expected | Arrived as | After shaping | Filled | What differs |
|---|---|---|---|---|---|---|---|
| `manager` | `workersManager` | `worker.workers_manager` | text | list of instances | text | full | arrives as list of instances, the synthetic tenant gives text |
| `org` | `costCenter` | `worker.cost_center` | text | instance | text | full | arrives as instance, the synthetic tenant gives text (the plan names no field for a worker's supervisory organisation, so the cost centre is the organisation unit here) |
| `mlevel` | `managementLevel` | `position.management_level` | number | instance | number | full | arrives as instance, the synthetic tenant gives number (an instance whose label starts with the level number; a label with no number needs a level map kept in the private store (level_map.json)) |
| `profile` | `jobProfile` | `worker.job_profile` | text | instance | text | full | arrives as instance, the synthetic tenant gives text |
| `family` | `jobFamily` | `job_profile.job_family` | text | list of instances | text | full | arrives as list of instances, the synthetic tenant gives text |
| `is_manager` | - | - | number | - | - | empty | not read (no field of the plan stands for the manager flag; the catalogue's JA-03 compares title with management level instead) |
| `grade` | `compensationGrade` | `position.compensation_grade` | text | instance | text | full | arrives as instance, the synthetic tenant gives text |
| `grade_profile` | `compensationGradeProfile` | `position.compensation_grade_profile` | text | instance | text | partial | arrives as instance, the synthetic tenant gives text |
| `compa_ratio` | `compa_Ratio` | `position.compa_ratio` | number | number held as text | number | full | arrives as number held as text, the synthetic tenant gives number |
| `penetration` | `payRangePenetration` | `position.pay_range_penetration` | number | number held as text | number | full | arrives as number held as text, the synthetic tenant gives number |
| `base_pay` | `totalBasePayAnnualizedInReportingCurrency_Amount` | `position.total_base_pay_annualized_in_reporting_currency_amount` | number | currency amount | number | full | arrives as currency amount, the synthetic tenant gives number (the reporting-currency amount, so every row is in one currency) |
| `fte` | `FTE` | `position.fte` | number | number held as text | number | full | arrives as number held as text, the synthetic tenant gives number |
| `gender` | `gender` | `worker.gender` | text | instance | text | partial | arrives as instance, the synthetic tenant gives text |
| `location` | `location` | `position.location` | text | instance | text | full | arrives as instance, the synthetic tenant gives text |
| `rating` | `rating_MostRecent` | `worker.rating_most_recent` | number | instance | number | partial | arrives as instance, the synthetic tenant gives number |
| `project_span` (optional) | - | - | number | - | - | empty | not read (project span needs the project reads (PSA-018), which this run skips) |
| `combined_span` (optional) | - | - | number | - | - | empty | not read (combined span is never estimated from line span and project span) |

## Columns that match

`id`, `hire_date`
