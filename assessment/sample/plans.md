# Fix plans (8 findings, as of 2026-12-01)

Each step is one row of the map chain: the table it changes, the business process and API operation that carry the change, the security domains on that table, and the groups the map says may start it. **Inferred** means at least one link in that row comes from the knowledge base's inference rather than documentation or a live system; check it before acting. No plan names people, and none drafts a termination or a job change.

## ASM-ORG-02: Managers of one (red)

**Why it matters.** A manager of one is a layer without a team: it slows approvals, blurs accountability, and often exists only to justify a grade. Each one is a quick, visible fix.

> **Consultation duty.** Fewer manager roles or posts can mean redundancies. The collective consultation duty starts when the restructure is proposed, before it is decided, and must cover ways of avoiding or reducing dismissals: for example 20 or more proposed redundancies at one establishment within 90 days in the UK (TULRCA s.188, at least 30 days before the first dismissal, or 45 days for 100 or more, with form HR1 to the Secretary of State under s.193), or the EU Collective Redundancies Directive 98/59/EC when redundancies are contemplated. Consult employee representatives at that point. This plan stops at the organisation and does not name people or roles to remove.

1. Remove the extra layer above managers of one, or give each a real team, by changing the organisation structure (Assign Superior).
   - Object: [`supervisory_organization`](https://workday-data-map.wdmap.workers.dev/#tables/supervisory_organization)
   - Process: [Reorganization / Assign Superior](https://workday-data-map.wdmap.workers.dev/#processes/reorganization) via `Human_Resources.Add_Update_Organization`
   - Security domains: Manage: Supervisory Organization, View: Supervisory Organization, Worker Data: Organizations
   - Who may start it: HR Partner, HR Administrator, Organization Administrator; approved by HR Partner
   - Evidence: inferred, grade B, confidence high (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->reorganization>Human_Resources.Add_Update_Organization';`

## ASM-JA-02: Manager or director titles on individual-contributor levels (red)

**Why it matters.** Manager titles on individual-contributor levels confuse employees and the market, inflate pay expectations, and make pay-equity groupings wrong.

1. For vacant positions with manager or director titles on individual-contributor levels, point the restrictions at a correctly named profile, or at a management-level profile if they really manage. Restrictions do not change the job of anyone already in a filled position; rename the profile itself (below) to fix those.
   - Object: [`position_restrictions`](https://workday-data-map.wdmap.workers.dev/#tables/position_restrictions)
   - Process: [Edit Position Restrictions](https://workday-data-map.wdmap.workers.dev/#processes/edit_position_restrictions) via `Staffing.Edit_Position_Restrictions`
   - Security domains: Worker Data: All Positions
   - Who may start it: HR Partner, HR Administrator; approved by HR Partner
   - Evidence: inferred, grade B, confidence high (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->edit_position_restrictions>Staffing.Edit_Position_Restrictions';`
- Configuration outside a business process: `Human_Resources.Submit_Job_Profile`, to rename the job profile (a task, not a business process). The map has no role for it; your security administrator grants it.

## ASM-JA-03: Manager flag that disagrees with the reporting line (red)

**Why it matters.** Workday routes approvals and security by the manager role. When the flag and the reporting line disagree, approvals go to the wrong person or nobody, and people see data they should not.

1. Fix the supervisory organisation's manager assignment where the manager flag disagrees with the reporting line, then check business process routing for the same organisations.
   - Object: [`supervisory_organization`](https://workday-data-map.wdmap.workers.dev/#tables/supervisory_organization)
   - Process: [Reorganization / Assign Superior](https://workday-data-map.wdmap.workers.dev/#processes/reorganization) via `Human_Resources.Add_Update_Organization`
   - Security domains: Manage: Supervisory Organization, View: Supervisory Organization, Worker Data: Organizations
   - Who may start it: HR Partner, HR Administrator, Organization Administrator; approved by HR Partner
   - Evidence: inferred, grade B, confidence high (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->reorganization>Human_Resources.Add_Update_Organization';`

## ASM-RW-01: Pay off market position (compa-ratio below 0.80 or above 1.20) (amber)

**Why it matters.** People far below midpoint are a flight risk; people far above are paying a premium that is hard to justify. Both are where pay review budget goes wrong.

1. Set review guidelines that move compa-ratios below 0.80 toward range over one or two cycles and hold those above 1.20. Apply through the review cycle's rules; do not draft individual pay changes from this report. Set this in the compensation review cycle (its guidelines, budget and eligibility rules), not as individual pay changes; read the cycle's participation rules through this operation to check who is in scope.
   - Object: [`compensation_review_process`](https://workday-data-map.wdmap.workers.dev/#tables/compensation_review_process)
   - Process: [Compensation Review](https://workday-data-map.wdmap.workers.dev/#processes/compensation_review) via `Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets`
   - Security domains: Process: Compensation Management Plan Employee Management, Process: Compensation Plan Employee Management by Organization
   - Who may start it: Compensation Administrator; approved by Manager (chain), Compensation Partner, Compensation Administrator
   - Evidence: inferred, grade C, confidence low (inferred: table_to_bp, bp_to_op)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->compensation_review>Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets';`

## ASM-RW-02: Pay outside the range (green or red circled) (red)

**Why it matters.** Pay outside the range breaks the pay policy you publish, and under EU pay transparency rules each case needs an objective reason you can show.

1. Set review guidelines for pay outside the range: move to minimum, or lump-sum only above maximum. Apply through the review cycle's rules; do not draft individual pay changes from this report. Set this in the compensation review cycle (its guidelines, budget and eligibility rules), not as individual pay changes; read the cycle's participation rules through this operation to check who is in scope.
   - Object: [`compensation_review_process`](https://workday-data-map.wdmap.workers.dev/#tables/compensation_review_process)
   - Process: [Compensation Review](https://workday-data-map.wdmap.workers.dev/#processes/compensation_review) via `Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets`
   - Security domains: Process: Compensation Management Plan Employee Management, Process: Compensation Plan Employee Management by Organization
   - Who may start it: Compensation Administrator; approved by Manager (chain), Compensation Partner, Compensation Administrator
   - Evidence: inferred, grade C, confidence low (inferred: table_to_bp, bp_to_op)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->compensation_review>Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets';`
- Configuration outside a business process: `Compensation.Put_Compensation_Grade`, to regrade where a range is wrong rather than the pay (a task, not a business process). The map has no role for it; your security administrator grants it.

## ASM-RW-04: Recent hires paid above longer-serving peers (red)

**Why it matters.** New hires paid above loyal incumbents is pay compression. Incumbents find out, then leave or ask for a rise; fixing it later costs more than budgeting for it now.

1. Budget a remediation pool for longer-serving incumbents in the flagged profiles at the next cycle. Apply through the review cycle's rules; do not draft individual pay changes from this report. Set this in the compensation review cycle (its guidelines, budget and eligibility rules), not as individual pay changes; read the cycle's participation rules through this operation to check who is in scope.
   - Object: [`compensation_review_process`](https://workday-data-map.wdmap.workers.dev/#tables/compensation_review_process)
   - Process: [Compensation Review](https://workday-data-map.wdmap.workers.dev/#processes/compensation_review) via `Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets`
   - Security domains: Process: Compensation Management Plan Employee Management, Process: Compensation Plan Employee Management by Organization
   - Who may start it: Compensation Administrator; approved by Manager (chain), Compensation Partner, Compensation Administrator
   - Evidence: inferred, grade C, confidence low (inferred: table_to_bp, bp_to_op)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->compensation_review>Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets';`

## ASM-PE-02: Worker categories with a gap of 5% or more (red)

**Why it matters.** Under EU Directive 2023/970, a gap of 5% or more in any category of equal-value work that you cannot justify triggers a mandatory joint pay assessment with worker representatives.

1. For each flagged category, document the objective factors or budget remediation within six months. Apply through the review cycle's rules; do not draft individual pay changes from this report. Set this in the compensation review cycle (its guidelines, budget and eligibility rules), not as individual pay changes; read the cycle's participation rules through this operation to check who is in scope.
   - Object: [`compensation_review_process`](https://workday-data-map.wdmap.workers.dev/#tables/compensation_review_process)
   - Process: [Compensation Review](https://workday-data-map.wdmap.workers.dev/#processes/compensation_review) via `Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets`
   - Security domains: Process: Compensation Management Plan Employee Management, Process: Compensation Plan Employee Management by Organization
   - Who may start it: Compensation Administrator; approved by Manager (chain), Compensation Partner, Compensation Administrator
   - Evidence: inferred, grade C, confidence low (inferred: table_to_bp, bp_to_op)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->compensation_review>Compensation_Review.Get_Compensation_Review_Participation_Rule_Sets';`

## ASM-DQ-01: Missing fields that pay equity and reward checks need (amber)

**Why it matters.** Every missing field makes a check blind for that person. Pay-equity reporting needs gender and category for everyone, so gaps here mean you cannot publish with confidence.

1. Assign a grade profile to every position.
   - Object: [`position_restrictions`](https://workday-data-map.wdmap.workers.dev/#tables/position_restrictions)
   - Process: [Edit Position Restrictions](https://workday-data-map.wdmap.workers.dev/#processes/edit_position_restrictions) via `Staffing.Edit_Position_Restrictions`
   - Security domains: Worker Data: All Positions
   - Who may start it: HR Partner, HR Administrator; approved by HR Partner
   - Evidence: inferred, grade B, confidence high (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->edit_position_restrictions>Staffing.Edit_Position_Restrictions';`
2. Invite workers to self-declare gender where the law allows. Workers enter it themselves; HR does not edit it for them.
   - Object: [`person`](https://workday-data-map.wdmap.workers.dev/#tables/person)
   - Process: [Change Personal Information](https://workday-data-map.wdmap.workers.dev/#processes/change_personal_information) via `Human_Resources.Change_Personal_Information`
   - Security domains: Person Data: Person Reports
   - Who may start it: Employee As Self; approved by HR Partner
   - Evidence: inferred, grade B, confidence high (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->change_personal_information>Human_Resources.Change_Personal_Information';`
3. Complete the outstanding performance reviews so ratings exist.
   - Object: [`performance_review`](https://workday-data-map.wdmap.workers.dev/#tables/performance_review)
   - Process: [Performance Review (Employee Review)](https://workday-data-map.wdmap.workers.dev/#processes/performance_review) via `Performance_Management.Start_Performance_Review`
   - Security domains: Worker Data: Performance Reviews
   - Who may start it: Manager, Talent Administrator, HR Partner; approved by Manager (next level), HR Partner
   - Evidence: inferred, grade B, confidence medium (inferred: table_to_bp)
   - Trace in the explorer's SQL tab: `select table_ids, bp_name, op_id, domain_ids, initiators, evidence_grade from chain where id = 'hr/->performance_review>Performance_Management.Start_Performance_Review';`

