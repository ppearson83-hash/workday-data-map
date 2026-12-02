# People data pack: notes (TH-003)

Five people and payroll-readiness checks that read one WQL source, `allActiveEmployees`. The field names were taken
from the TH-018 bulk read of that source (its field list and rows are in the private capture store, not in the repo).
The fixture `health/fixtures/people_data.json` is synthetic.

## Why plain column selects
Each query is `SELECT workdayID, <fields> FROM allActiveEmployees` with no WHERE, and the rule is a `fail_when`.
A WHERE would read fewer rows, but a plain select has the same text after FROM as the bulk read, so the offline
replay can answer it from the bulk parts (`health/capture.py` `bulk_call`) and the live page runs the very same check.
Cost on the live page: one call per 200 active employees per check, up to `max_rows` (2000).

## Fields used
- HC-D-014: `workAddress_Country` (text), `hasFormI_9` (boolean), `hireDate`
- HC-D-018: `gender`, `compensationGrade`
- HC-D-020: `gender`, `costCenter`, `location`, `jobProfile`, `supervisoryOrganization`
- HC-D-024: `payRangePenetration` (a ratio as text, 0 = range minimum, 1 = range maximum)
- HC-D-030: `payGroup`

No check reads a pay amount, a name, a date of birth, an address or a national identifier
(`tests/test_health_snapshot.py` checks the query text).

## Known limits
- **HC-D-014** covers US employees and Form I-9 only. A tenant that keeps I-9 evidence outside Workday fails for every
  US employee; that is the catalogue's rule, and a severity-5 red caps the score, so read the result with that in mind.
- **HC-D-018** tests gender and compensation grade. Annualised base pay is left out so the check never reads pay;
  the population is every active employee, not only the entities in scope of pay transparency reporting.
- **HC-D-020** leaves out the manager (the top of the organisation has none) and the "inactive organisation or no
  valid job profile" half of the catalogue metric.
- **HC-D-024** counts employees, not filled positions, and keeps employees with no range in the denominator.
- **HC-D-030** tests the pay group only, not payment elections or external pay groups.
- A tenant with more than `max_rows` active employees is read in part: the population count is right, the failing
  count is a lower bound. Raise `max_rows` or move the rule into a WHERE for a large tenant.

## Raw data captured but still without a check
These have raw data in the capture store and no honest rule yet (TH-003 left them skipped, never guessed):
HC-C-004 and HC-C-014 (need the list of in-scope business process types and sensitive domains, and a pattern match
the runner does not have), HC-C-005 and HC-C-006 (need the review register and the grant events), HC-C-015 and
HC-I-009 (name patterns and per-group domain counts), HC-C-023 (needs the custom report definitions), HC-D-019
(duplicates need grouping; date order needs a field-to-field comparison), HC-D-033, HC-I-002, HC-I-005 and HC-I-014
(need payroll results, or a tag saying which integration systems are payroll, background-check or benefits feeds).
HC-D-025 and HC-D-037: the bulk read of their sources returned no part at all, because every field needs a prompt
or a data source filter, so there is nothing to evaluate.
