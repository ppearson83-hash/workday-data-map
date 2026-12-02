# What the findings cost (8 findings, as of 2026-12-01)

Staying as you are leaves about £195,600 to £420,200 a year at stake on the findings that can be priced with a fitting basis: pay spent above the agreed bands for as long as nothing changes, and the yearly pay lift that closing the gaps the organisation is exposed on would cost.
None of these findings needs you to leave Workday: every one can be fixed in place, so leaving would recover none of this cost that fixing in Workday would not.
A further £35,000 to £75,000 on 1 finding(s) rests on a heuristic or an ill-fitting benchmark and is left out of that total.

Pricing library 2026.12.1, benchmark library 2026.12.3. Pay here is base pay per FTE from the extract. The owner's pay transparency decision (hr#3) defines pay as base plus variable pay and benefits in kind, so every pay figure here is a lower bound until the extract carries those. All figures are yearly, in GBP; the high end includes employer on-costs of 25%. No figure is a count of posts or people to remove.

| Finding | Status | Verdict | Yearly cost | In the total |
|---|---|---|---|---|
| ASM-ORG-02 Managers of one | red | Fix in Workday by configuration or data correction | not priced |  |
| ASM-JA-02 Manager or director titles on individual-contributor levels | red | Fix in Workday by configuration or data correction | not priced |  |
| ASM-JA-03 Manager flag that disagrees with the reporting line | red | Fix in Workday by configuration or data correction | not priced |  |
| ASM-RW-01 Pay off market position (compa-ratio below 0.80 or above 1.20) | amber | Fix in Workday by configuration or data correction | not priced |  |
| ASM-RW-02 Pay outside the range (green or red circled) | red | Fix in Workday by configuration or data correction | £55,000 to £68,800 | yes |
| ASM-RW-04 Recent hires paid above longer-serving peers | red | Fix in Workday by configuration or data correction | £140,600 to £351,400 | yes |
| ASM-PE-02 Worker categories with a gap of 5% or more | red | Fix in Workday by configuration or data correction | £35,000 to £75,000 | no: the finding's benchmark does not fit this organisation's size (organisations of 150+ workers, all sectors, EU (joint pay assessment follows the Art. 9 report; 100-149 from 2031), 2023) |
| ASM-DQ-01 Missing fields that pay equity and reward checks need | amber | Fix in Workday by configuration or data correction | not priced |  |

Not priced: 5. Verdicts: 8 fix by configuration, 0 fix with partner work, 0 leave.

## ASM-ORG-02: Managers of one

**Verdict.** Fix in Workday by configuration or data correction. Organisation changes run through Reorganization and Add_Update_Organization (see the fix plan).
Fixed in the free system by: HR core: supervisory organisations (blueprint/hr).

**Not priced.** Fewer than 5 people in that group of managers, so a sum would come close to one person's pay.

## ASM-JA-02: Manager or director titles on individual-contributor levels

**Verdict.** Fix in Workday by configuration or data correction. Renaming a profile is Submit_Job_Profile.
Fixed in the free system by: HR core: job architecture (blueprint/hr).

**Not priced.** Misleading titles cost in mis-routed approvals and market pricing, which the extract does not measure.

## ASM-JA-03: Manager flag that disagrees with the reporting line

**Verdict.** Fix in Workday by configuration or data correction. Manager assignment on the supervisory organisation is configuration.
Fixed in the free system by: HR core: supervisory organisations (blueprint/hr).

**Not priced.** A wrong manager flag misroutes approvals and security; the cost is not in the extract.

## ASM-RW-01: Pay off market position (compa-ratio below 0.80 or above 1.20)

**Verdict.** Fix in Workday by configuration or data correction. Moves are applied through the compensation review cycle's guidelines.
Fixed in the free system by: HR: compensation review (HR-012).

**Not priced.** Nobody is below a compa-ratio of 0.80; pay above the band is priced on ASM-RW-02 (pay above the range maximum), so it is not counted twice.

## ASM-RW-02: Pay outside the range (green or red circled)

**Verdict.** Fix in Workday by configuration or data correction. Pay to minimum goes through the review cycle; regrading a wrong range is Put_Compensation_Grade.
Fixed in the free system by: HR: compensation grades (HR-012).

**Yearly cost.** £55,000 to £68,800 (computed basis). Cost to lift pay below the range minimum to the minimum, plus the yearly pay above the range maximum. The range is solved from each worker's compa-ratio and range penetration, so no range table is needed. On-costs widen the high end.
- Formula: lift pay below the range minimum to the minimum, plus pay above the range maximum (yearly); high end includes employer on-costs of 25% (practice)
- Inputs: above_people = 10, above_pay_total = 55000

## ASM-RW-04: Recent hires paid above longer-serving peers

**Verdict.** Fix in Workday by configuration or data correction. A remediation pool is set in the compensation review cycle.
Fixed in the free system by: HR: compensation review (HR-012).

**Yearly cost.** £140,600 to £351,400 (computed basis). Cost to lift longer-serving peers, in each profile and grade profile with a new-hire premium, halfway (low) or all the way (high) to the median pay of the recent hires.
- Formula: longer-serving peers below the recent hires' median: half (low) or all (high) of the gap, per FTE x FTE; high end includes employer on-costs of 25% (practice)
- Inputs: peers_to_lift = 24, full_gap_pay_total = 281100

## ASM-PE-02: Worker categories with a gap of 5% or more

**Verdict.** Fix in Workday by configuration or data correction. Remediation goes through the compensation review cycle; the joint pay assessment itself is a process, not a system change.
Fixed in the free system by: HR: pay transparency (HR-017, HR-018).

**Yearly cost.** £35,000 to £75,000 (regulation basis). In each worker category at or over the 5% trigger, the cost to lift the lower-paid gender to 95% (low) or 100% (high) of the other gender's median pay per FTE.
- Formula: in each flagged category, lift the lower-paid gender to 95% (low) or 100% (high) of the other's median pay per FTE; high end includes employer on-costs of 25% (practice)
- Inputs: categories = 1, people_to_lift = 5
- Left out of the total: the finding's benchmark does not fit this organisation's size (organisations of 150+ workers, all sectors, EU (joint pay assessment follows the Art. 9 report; 100-149 from 2031), 2023).

## ASM-DQ-01: Missing fields that pay equity and reward checks need

**Verdict.** Fix in Workday by configuration or data correction. Grades and reviews are data entry; gender is self-declared.
Fixed in the free system by: HR core (blueprint/hr).

**Not priced.** Missing fields cost in reports that cannot be run; the cost is not in the extract.

