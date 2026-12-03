# People data pack: notes (TH-003)

Five people and payroll-readiness checks on one WQL source, `allActiveEmployees`. The field names were taken from the
TH-018 bulk read of that source (its field list and rows are in the private capture store, not in the repo). The
fixture `health/fixtures/people_data.json` is synthetic.

**Not yet run on a live tenant.** The fields exist and the rules were replayed on the bulk read, but the WHERE
clauses themselves have not been sent to Workday: whether `workAddress_Country = "..."`, `hasFormI_9 = false` and a
numeric test on `payRangePenetration` are accepted as written is unconfirmed. Record the calls
(`python3 health/capture.py plan <store>` lists every pack call with no recording, these included) and compare
with the snapshot before relying on the live results.

## Two counts per check, nothing of a worker selected
Each check is a `failing` query (`SELECT workdayID FROM allActiveEmployees WHERE ...`) and a `population` query
(`SELECT workdayID FROM allActiveEmployees`). The runner uses their `total`s and the failing ids (hashed) as
evidence. So a run costs 2 calls per check whatever the head count, and no value of a worker (gender, country, pay
position, pay group) travels to the page's server or into a recording: the WHERE names the field, Workday tests it.
`tests/test_health_snapshot.py` fails the build if one of these checks selects anything but the id, reads rows back
to filter them, or tests a pay amount, an identifier or a name.

The WHEREs use only `is empty`, `=`, `<` and `>`, joined by AND only or by OR only. That is the subset the offline
replay evaluates on a bulk read of the source (`health/capture.py` `parse_where`), so the snapshot and the live page
run the same check.

## Fields tested
- HC-D-014: `workAddress_Country` (text), `hasFormI_9` (boolean), `hireDate`
- HC-D-018: `gender`, `compensationGrade` (emptiness only)
- HC-D-020: `gender`, `costCenter`, `location`, `jobProfile`, `supervisoryOrganization` (emptiness only)
- HC-D-024: `payRangePenetration` (a ratio, 0 = range minimum, 1 = range maximum)
- HC-D-030: `payGroup` (emptiness only)

## Thresholds against the catalogue
- **HC-D-014**: the WHERE counts only employees hired more than 3 days before the run date, so every counted row is
  beyond the statutory window, which the catalogue makes red: `amber_max` is 0. Hires still inside the window (the
  catalogue's amber) are not counted.
- **HC-D-030**: the catalogue's amber is new hires inside the current pay period and its red is anyone hired before
  the last pay date. The pay calendar is not read, so any employee without a pay group is red: `amber_max` is 0.
- HC-D-018, HC-D-020 and HC-D-024 use the catalogue's percentage bands.

## Known limits
- **HC-D-014** covers US employees and Form I-9 only. A tenant that keeps I-9 evidence outside Workday fails for every
  US employee; that is the catalogue's rule, and a severity-5 red caps the score, so read the result with that in mind.
- **HC-D-018** tests gender and compensation grade. Annualised base pay is left out so the check never touches pay;
  the population is every active employee, not only the entities in scope of pay transparency reporting.
- **HC-D-020** leaves out the manager (the top of the organisation has none) and the "inactive organisation or no
  valid job profile" half of the catalogue metric.
- **HC-D-024** counts employees, not filled positions, and keeps employees with no range in the denominator.
- **HC-D-030** tests the pay group only, not payment elections or external pay groups.

## Raw data captured but still without a check
These have raw data in the capture store and no honest rule yet (TH-003 left them skipped, never guessed):
HC-C-004 and HC-C-014 (need the list of in-scope business process types and sensitive domains, and a pattern match
the runner does not have), HC-C-005 and HC-C-006 (need the review register and the grant events), HC-C-015 and
HC-I-009 (name patterns and per-group domain counts), HC-D-033, HC-I-002, HC-I-005 and HC-I-014
(need payroll results, or a tag saying which integration systems are payroll, background-check or benefits feeds).
HC-C-023 and the duplicate and date-order half of HC-D-019 are now assessment engine rules in the data quality and
configuration pack (`health/dataconfig`, TH-010), which read the report field list and the employment records
from an extract rather than from WQL.
HC-D-025 and HC-D-037: the bulk read of their sources returned no part at all, because every field needs a prompt
or a data source filter, so there is nothing to evaluate.
