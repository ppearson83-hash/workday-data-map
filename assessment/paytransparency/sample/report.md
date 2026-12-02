# Pay transparency readiness, reporting year 2026

24 workers in the export. Capture list 2026.1.

> Directive (EU) 2023/970 (pay transparency). Transposition was due 7 June 2026. Employers with 150+ workers report on calendar year 2026 by 7 June 2027 (Art. 9(2)); 100-149 workers first report by 7 June 2031. National laws can add duties or bring dates forward: confirm against the law of each country you employ in.

## Key insights

- **Worker categories:** Worker categories cannot yet be formed: 6 workers missing job family; 6 workers missing compensation grade. Category gaps (PE-02) and a joint pay assessment cannot be produced until this is fixed.
- **Pay components missing:** The export has no bonus and variable pay paid in 2026. Article 3 counts every component of pay, so a gap on base pay alone understates or overstates the reported gap. Add these to the extract.
- **Records to fix before 31 December:** 6 workers without job family; 6 workers without compensation grade; 1 worker without base pay, annualised. The HR-only file lists who they are; it stays with HR.

## Checks, in order

| Check | Status | What blocks it | Article |
|---|---|---|---|
| PE-03 Worker categories of equal value can be formed | Blocked | 6 workers missing job family; 6 workers missing compensation grade | Art. 4(4), Art. 9(1)(g) |
| JA-01 Job profiles complete enough to drive categories | Blocked | 1 profile missing job family; 1 profile missing grade | Art. 4(4) |
| PE-01 Unadjusted gender pay gap: mean, median, quartiles and variable pay | Blocked | 1 worker missing base pay, annualised; not in the export: bonus and variable pay paid in 2026 | Art. 9(1)(a)-(f) |
| PE-02 Gap by worker category (and the 5% joint assessment trigger) | Blocked | 1 worker missing base pay, annualised; 6 workers missing job family; 6 workers missing compensation grade; not in the export: bonus and variable pay paid in 2026 | Art. 9(1)(g), Art. 10 |
| PE-04 Pay range shown to candidates | No data given | No requisitions export was given, so postings cannot be checked. | Art. 5(1) |
| PE-05 Remediation cost for unexplained gaps | Blocked | 1 worker missing base pay, annualised; 6 workers missing job family; 6 workers missing compensation grade | Art. 10(2)(e) |

### PE-03: Worker categories of equal value can be formed

**Status:** Blocked. 6 workers missing job family; 6 workers missing compensation grade

**Why it matters:** Every gap the directive asks for is reported by category of equal value. If workers cannot be placed in a category, the category indicators and any joint pay assessment cannot be produced at all.

**What to do:** Give every job profile a family, grade and management level, and every worker a job profile, before 31 December; then agree the categories with a job evaluation.

*Needs:* job_profile, job_family, grade, mlevel. *Article:* Art. 4(4), Art. 9(1)(g).

### JA-01: Job profiles complete enough to drive categories

**Status:** Blocked. 1 profile missing job family; 1 profile missing grade

**Why it matters:** Categories are built from job profiles. A profile with no family, grade or level puts every worker who holds it outside any category.

**What to do:** Complete the listed profiles in Workday (Edit Job Profile) and retire single-use ones into generic profiles.

*Needs:* job_profile, job_family, grade, mlevel. *Article:* Art. 4(4).

Incomplete job profiles: Analyst II.

### PE-01: Unadjusted gender pay gap: mean, median, quartiles and variable pay

**Status:** Blocked. 1 worker missing base pay, annualised; not in the export: bonus and variable pay paid in 2026

**Why it matters:** These indicators are the public report. Variable pay and benefits count as pay, so a missing component makes the published gap wrong, and the 2026 values cannot be rebuilt after the year closes.

**What to do:** Make sure every worker has gender, FTE and base pay, and that 2026 bonus, allowance and benefit-in-kind amounts are captured per worker before year end. Write 0 where nothing was paid: a blank amount counts as missing.

*Needs:* gender, base_pay, fte, bonus, allowances, benefits_in_kind. *Article:* Art. 9(1)(a)-(f).

### PE-02: Gap by worker category (and the 5% joint assessment trigger)

**Status:** Blocked. 1 worker missing base pay, annualised; 6 workers missing job family; 6 workers missing compensation grade; not in the export: bonus and variable pay paid in 2026

**Why it matters:** A gap of 5% or more in any category that you cannot justify by objective, gender-neutral criteria triggers a joint pay assessment with worker representatives.

**What to do:** Fix categories first (PE-03), then capture every pay component per worker.

*Needs:* gender, base_pay, fte, job_family, grade, bonus, allowances, benefits_in_kind. *Article:* Art. 9(1)(g), Art. 10.

### PE-04: Pay range shown to candidates

**Status:** No data given. No requisitions export was given, so postings cannot be checked.

**Why it matters:** Candidates must get the initial pay or its range before the interview. Postings without a range are a compliance breach from the day the national law applies.

**What to do:** Export open requisitions with location and compensation range, and add a range to every posting in a covered country.

*Needs:* requisition_id, location, range_min, range_max. *Article:* Art. 5(1).

### PE-05: Remediation cost for unexplained gaps

**Status:** Blocked. 1 worker missing base pay, annualised; 6 workers missing job family; 6 workers missing compensation grade

**Why it matters:** A joint pay assessment must include remediation measures. Knowing the cost range before the report is published turns a surprise into a budget line.

**What to do:** Complete PE-02 inputs and hire dates; then run the people pack's adjusted gap to size remediation.

*Needs:* gender, base_pay, fte, job_family, grade, hire_date. *Article:* Art. 10(2)(e).

## Field coverage

| Field | Workday source | In export | Workers missing |
|---|---|---|---|
| Gender | Worker > Gender (WQL allWorkers: gender) | yes | 0 |
| Job profile | Worker > Job Profile (WQL allWorkers: jobProfile) | yes | 0 |
| Job family | Job Profile > Job Family (SOAP Get_Job_Profiles) | yes | 6 |
| Compensation grade | Worker > Compensation Grade (WQL allWorkers) | yes | 6 |
| Management level | Job Profile > Management Level (SOAP Get_Job_Profiles) | yes | 0 |
| Location and country | Worker > Location (WQL allWorkers: location) | yes | 0 |
| FTE / scheduled hours | Position > FTE (WQL allWorkers) | yes | 0 |
| Hire date | Worker > Hire Date (WQL allWorkers: hireDate) | yes | 0 |
| Base pay, annualised | Worker > Total Base Pay Annualized (WQL allWorkers) | yes | 1 |
| Bonus and variable pay paid in 2026 | Payroll results or One-Time Payment events for 2026 (SOAP Get_Payroll_Results / report on One-Time Payments) | no |  |
| Allowances paid in 2026 | Allowance plan assignments and payroll earnings (SOAP Get_Workers compensation section) | yes | 0 |
| Benefits in kind (cash value) | Payroll earnings coded as benefit in kind, e.g. company car (SOAP Get_Payroll_Results); confirm the earning codes in the tenant | yes | 0 |

## Frozen dataset

- Content SHA-256: `fab7bb077bda1ebe49f9e631514dc52adaca5b543c6ba9feb1968bb889b5ea2a`
- Rows: 24; run date 2026-12-02; rules 2026.1+01712ca7e8ad
- Result SHA-256: `16fece250ade20f0f5931ec665be4f8ac7c8ff4a5652adeabd7f1d7afdf84f1c`

Rerun on frozen_workers.csv to reproduce the same hash and the same result.
