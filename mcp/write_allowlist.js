// Live tenant write allow-list (SEC-024, AI-024). The ONLY operations tenant_soap_call and tenant_rest_write may send.
//
// Each entry carries one SEC-002 tier (backlog/decisions/SEC-002-autonomy-policy.md) and who reviewed it, when.
//   draft_only      the caller may not set Auto_Complete; the server sends Business_Process_Parameters with
//                   Auto_Complete false, so Workday does not auto-complete the process steps and people act on them.
//                   Use only for operations whose request has Business_Process_Parameters.
//   rule_completed  sent as the signed-in person after their confirmed preview; Workday's own routing still applies.
//   human_only      never allowed here. tests/live.test.js fails the build if an entry is human_only or its name
//                   falls in a human_only family (hire, termination, pay, bank, role assignment, journals, invoices,
//                   payments, revenue). Those must be done by a person in the Workday UI.
//
//   tenant_build_only  listed so both sides agree on the tier, but only Tenant Build's fixed builder sends it; the live
//                   server refuses it (tenant_build_only).
//
// To add an operation: one entry, a tier, a reviewer and a date, in a reviewed PR. Keep the list short.
// REST `path` patterns are segments after the tenant; `{id}` matches one id segment, nothing else is a wildcard.
// REST entries also name their catalog `op_id` (kb/kb-contract.md), which the write record (AI-025) carries.
export const REVIEWED = { by: 'owner (standing approval to take the recommended option)', on: '2026-12-01' };

export default {
  version: 1,
  soap: [
    { op: 'Absence_Management.Enter_Time_Off', tier: 'rule_completed', why: 'Time off request for the signed-in worker; Workday routes it for approval.', ...REVIEWED },
    { op: 'Time_Tracking.Put_Reported_Time_Blocks_for_Worker', tier: 'rule_completed', why: 'Reported time; Workday time approval still applies.', ...REVIEWED },
    { op: 'Professional_Services_Automation.Add_Update_Expense_Report', tier: 'draft_only', why: 'Expense report; Auto_Complete is forced false so approvals stay with people.', ...REVIEWED },
    { op: 'Resource_Management.Put_Project_Task', tier: 'rule_completed', why: 'Project plan task (setup data, no money, no business process).', ...REVIEWED },
    { op: 'Human_Resources.Put_Location', tier: 'rule_completed', why: 'Location setup data on a demo or sandbox tenant (no business process).', ...REVIEWED },
    { op: 'Human_Resources.Add_Update_Organization', tier: 'rule_completed', why: 'Organisation setup data (supervisory, cost centre, location hierarchy) on a demo or sandbox tenant (no business process, no manager). Tenant Build only: the live server refuses it, because free-form request_xml could move organisations or change staffing models.', tenant_build_only: true, ...REVIEWED },
    { op: 'Human_Resources.Put_Job_Family', tier: 'rule_completed', why: 'Job family setup data on a demo or sandbox tenant (no business process).', ...REVIEWED },
    { op: 'Human_Resources.Put_Job_Family_Group', tier: 'rule_completed', why: 'Job family group setup data on a demo or sandbox tenant (no business process).', ...REVIEWED },
    { op: 'Human_Resources.Submit_Job_Profile', tier: 'draft_only', why: 'Job profile setup data; on this server Auto_Complete is forced false so people act on the Create Job Profile steps. (Tenant Build alone may complete it on a listed demo tenant, rule R-SETUP-002.)', ...REVIEWED },
  ],
  rest: [
    { method: 'POST', service: 'absenceManagement', path: 'workers/{id}/requestTimeOff', tier: 'rule_completed', op_id: 'Time_Off_and_Leave.create_absenceManagement_workers_requestTimeOff', why: 'Time off request; Workday routes it for approval.', ...REVIEWED },
  ],
};

// Families SEC-002 makes human_only. Matched against "Service.Operation" and REST "service/path".
export const HUMAN_ONLY = /hire|terminat|separation|severance|rehire|compensation|salary|bonus|stock|allowance|pay(roll|ment|slip|ee|out|check|_?group|_?run|_?result|_?input|_?component|_?rate|_?election)|^pay|bank|settlement|remittance|role_?assign|assign\w*_?roles?|security_?group|journal|accounting_?entr|ledger|invoice|revenue|billing/i;
export const TIERS = ['draft_only', 'rule_completed', 'human_only'];
