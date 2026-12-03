# Board pack: people assessment (2026-12-01)

134 people. Every manager's team sheet was issued on 2026-12-02 (22 sheets) before this pack. Benchmark library 2026.12.6, pricing library 2026.12.2.

## Summary

- 6 red and 2 amber findings across 19 people checks. (ASM-PE-02, ASM-JA-03, ASM-ORG-02, ASM-JA-02, ASM-RW-02, ASM-RW-04, ASM-DQ-01, ASM-RW-01)
- Lowest maturity: Org design, Job architecture, Reward, Pay equity, Data quality at 2 of 4 (Defined). (ASM-ORG-01, ASM-ORG-02, ASM-ORG-03, ASM-ORG-04, ASM-ORG-05, ASM-ORG-06, ASM-JA-01, ASM-JA-02, ASM-JA-03, ASM-JA-04, ASM-RW-01, ASM-RW-02, ASM-RW-03, ASM-RW-04, ASM-RW-05, ASM-PE-01, ASM-PE-02, ASM-PE-03, ASM-DQ-01)
- Staying as you are costs £55,000 to £68,800 a year; none of the priced fixes needs a pay lift. (ASM-RW-02)
- Listed below but left out of those figures (heuristic, ill-fitting benchmark, context only, or already counted): fixing £40,000 to £75,000 a year. (ASM-PE-02)
- Every finding can be fixed in Workday; none needs you to leave it. (ASM-PE-02, ASM-JA-03, ASM-ORG-02, ASM-DQ-01, ASM-JA-02, ASM-RW-02, ASM-RW-04, ASM-RW-01)
- Findings are ranked by severity and 10 interview answers; ASM-PE-02 ranks first. (ASM-PE-02, ASM-JA-03, ASM-ORG-02, ASM-DQ-01, ASM-JA-02, ASM-RW-02, ASM-RW-04, ASM-RW-01)
- fewer than 5 team(s) carry an annotation (fewer than 5 player-coach); they explain findings and are still counted. (ASM-ORG-01, ASM-ORG-02)
- Scores for Job architecture, Pay equity rest partly on checks the map only partly supports. (ASM-JA-03, ASM-PE-01)

## Maturity by pack

Rule: Each assessable check scores 2 when green, 1 when amber and 0 when red. The pack's score is floor(4 x points / most points possible), so all green is 4. A pack with any red finding scores at most 2. A pack where fewer than half its checks could be assessed is not scored.

| Pack | Score | Level | Red | Amber | Green | Not assessable | Findings behind it |
|---|---|---|---|---|---|---|---|
| Org design | 2 | Defined | 1 | 0 | 5 | 0 | ASM-ORG-01, ASM-ORG-02, ASM-ORG-03, ASM-ORG-04, ASM-ORG-05, ASM-ORG-06 |
| Job architecture | 2 | Defined | 2 | 0 | 2 | 0 | ASM-JA-01, ASM-JA-02, ASM-JA-03*, ASM-JA-04 |
| Reward | 2 | Defined | 2 | 1 | 2 | 0 | ASM-RW-01, ASM-RW-02, ASM-RW-03, ASM-RW-04, ASM-RW-05 |
| Pay equity | 2 | Defined | 1 | 0 | 2 | 0 | ASM-PE-01*, ASM-PE-02, ASM-PE-03 |
| Data quality | 2 | Defined | 0 | 1 | 0 | 0 | ASM-DQ-01 |

\* the map only partly supports this check from the catalog alone; confirm the data before acting.

## Operating model signals

- Layers from the top: 4 layers, counting the top role (green, ASM-ORG-04)
- Managers with one or two reports: 13.6% (green, ASM-ORG-01)
- Managers with more than 15 reports: 0 (green, ASM-ORG-03)
- Manager share of base pay: 24.6% (green, ASM-ORG-05)
- Job profiles with one person: 16.7% (green, ASM-JA-01)

## Findings

### ASM-PE-02: Worker categories with a gap of 5% or more (red)

- Measured: fewer than 5 (Pay equity; threshold basis: regulation)
- Why it matters: Under EU Directive 2023/970, a gap of 5% or more in any category of equal-value work that you cannot justify triggers a mandatory joint pay assessment with worker representatives.
- What to do: For each flagged category, document the objective factors or budget remediation within 6 months.
- Who can fix: The reward lead, reporting to the executive sponsor for pay equity. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: fixing £40,000 to £75,000 a year (regulation basis: In each worker category at or over the 5% trigger, the cost of raising the lower-paid gender's pay in proportion until its median reaches 96% (low, just under the trigger) or 100% (high) of the other gender's median pay per FTE. When ASM-PE-03 is priced, the same unexplained gap counts there.) Left out of the headline: the finding's benchmark does not fit this organisation's size (organisations of 150+ workers, all sectors, EU (joint pay assessment follows the Art. 9 report; 100-149 from 2031), 2023).

### ASM-JA-03: Manager flag that disagrees with the reporting line (red)

- Measured: fewer than 5 (Job architecture; threshold basis: heuristic)
- Why it matters: Workday routes approvals and security by the manager role. When the flag and the reporting line disagree, approvals go to the wrong person or nobody, and people see data they should not.
- What to do: Fix the supervisory org assignment or the manager role; check business process routing for the same orgs.
- Who can fix: HR operations, who keep the manager flag in step with the reporting line. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. A wrong manager flag misroutes approvals and security; the cost is not in the extract.
- **Partly supported:** the check catalogue has no row DQ-05, so the map's support for it is unknown.

### ASM-ORG-02: Managers of one (red)

- Measured: fewer than 5 (Org design; threshold basis: benchmark)
- Why it matters: A manager of one is a layer without a team: it slows approvals, blurs accountability, and often exists only to justify a grade. Each one is a quick, visible fix.
- What to do: Merge the one-person team into the layer above, or give the manager a real team; nobody needs to leave.
- Who can fix: The HR business partner with the line leader, through an organisation design review. In Workday, the groups that may start Reorganization / Assign Superior: HR Partner, HR Administrator, Organization Administrator (inferred from the map; confirm the groups in the tenant).
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. Fewer than 5 people in that group of managers, so a sum would come close to one person's pay.
- Line span and project span side by side: managers of one on line span: fewer than 5; of these, also leading a project team: fewer than 5; managers of one on combined span (line plus project): fewer than 5.
- fewer than 5 of the teams behind this finding carry an annotation; they are still counted.

### ASM-DQ-01: Missing fields that pay equity and reward checks need (amber)

- Measured: 3.0% (Data quality; threshold basis: heuristic)
- Why it matters: Every missing field makes a check blind for that person. Pay-equity reporting needs gender and category for everyone, so gaps here mean you cannot publish with confidence.
- What to do: Assign grade profiles to every position; ask workers to self-declare gender where law allows; complete reviews.
- Who can fix: HR operations, who own the worker record; each missing field lists the groups that may set it, below.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. Missing fields cost in reports that cannot be run; the cost is not in the extract.
- no gender (fewer than 5): the groups that may start the process that sets it (Change Personal Information) are Employee As Self, HR Partner, HR Administrator (inferred from the map, confirm in the tenant). The worker declares it; HR does not supply it.
- no current rating (fewer than 5): the groups that may start the process that sets it (Performance Review (Employee Review)) are Manager, Talent Administrator, HR Partner (inferred from the map, confirm in the tenant).

### ASM-JA-02: Manager or director titles on individual-contributor levels (red)

- Measured: 6 (Job architecture; threshold basis: heuristic)
- Why it matters: Manager titles on individual-contributor levels confuse employees and the market, inflate pay expectations, and make pay-equity groupings wrong.
- What to do: Rename the profile (e.g. 'Account Executive') or move it to a management level if it manages people.
- Who can fix: The job architecture or reward lead, who owns the job catalogue. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. Misleading titles cost in mis-routed approvals and market pricing, which the extract does not measure.

### ASM-RW-02: Pay outside the range (green or red circled) (red)

- Measured: 10 (Reward; threshold basis: benchmark)
- Why it matters: Pay outside the range breaks the pay policy you publish, and under EU pay transparency rules each case needs an objective reason you can show.
- What to do: Below min: move to minimum. Above max: red-circle with lump-sum increases only, or regrade.
- Who can fix: The reward lead, through the pay review. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: staying £55,000 to £68,800 a year (computed basis: Cost to lift pay below the range minimum to the minimum, plus the yearly pay above the range maximum. The range is solved from each worker's compa-ratio and range penetration, so no range table is needed. On-costs widen the high end.)

### ASM-RW-04: Recent hires paid above longer-serving peers (red)

- Measured: fewer than 5 (Reward; threshold basis: practice)
- Why it matters: New hires paid above loyal incumbents is pay compression. Incumbents find out, then leave or ask for a rise; fixing it later costs more than budgeting for it now.
- What to do: Review incumbents in the same profile at the next pay review; budget the gap as remediation.
- Who can fix: The reward lead with talent acquisition, who set offer pay. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. Every group with a new-hire premium has fewer than 5 recent hires, so their median would come close to one person's pay.

### ASM-RW-01: Pay off market position (compa-ratio below 0.80 or above 1.20) (amber)

- Measured: 7.5% (Reward; threshold basis: benchmark)
- Why it matters: People far below midpoint are a flight risk; people far above are paying a premium that is hard to justify. Both are where pay review budget goes wrong.
- What to do: Raise those below 0.80 over one or two cycles; freeze or red-circle those above 1.20 and check their grade.
- Who can fix: The reward lead, through the pay review. The map does not yet name the Workday groups for this fix; confirm them in the tenant.
- Verdict: Fix in Workday by configuration or data correction
- Yearly cost: not priced. Nobody is below a compa-ratio of 0.80; pay above a compa-ratio of 1.20 is priced on ASM-RW-02 where it is also above the range maximum.

## Interview

Questions 2026.12.1; the answers reorder findings and never change a status.

- Q01 Reduce cost: Cost reviews start with the structure and the cost of management.
- Q02 Reports nobody trusts: Untrusted reports usually trace back to missing fields and messy job data.
- Q03 Yes: Reporting will be required, so gaps and the gender and category data behind them come first.
- Q06 A mix: Line spans tell part of the story. This applies only when the extract has no project span.
- Q09 Legal and compliance risk: Equal pay claims and reports that cannot be filed are the main people risks.
- Q10 No owner: Without an owner, data gaps grow and every other check gets less reliable.

## Pay

Pay here is base pay per FTE from the extract. The owner's pay transparency decision (hr#3) defines pay as base plus variable pay and benefits in kind, so every pay figure here is a lower bound until the extract carries those.

This pack names no person and carries no detail rows. Each manager has their own team sheet with the numbers for their organisation.
