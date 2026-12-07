// Editorial reference architectures. Process and SOP identifiers refer to the published catalogues.
export const LANDSCAPES = {
  payroll: {
    label: 'Payroll to finance', cycle: 'payroll_cycle', cycleName: 'Monthly payroll',
    description: 'HR and time data feed the payroll calculation. Approved results go to Finance for posting and to the payment service for settlement. The payroll engine may be Workday Payroll or an external provider.',
    sources: ['Workday HCM', 'Time and absence'], core: 'Payroll engine', destinations: ['Finance ledger', 'Bank or payment service'],
    exchanges: [
      ['Workday HCM', 'Payroll engine', 'Effective-dated worker and pay changes', 'Payroll cut-off', 'Payroll administrator', 'Compare accepted worker changes with the approved input register.', 'payroll_input', 'payroll_inputs'],
      ['Time and absence', 'Payroll engine', 'Approved hours, overtime and absence', 'Time approval closes', 'Payroll administrator', 'Reconcile accepted hours and rejected entries before calculation.', 'payroll_input', 'payroll_inputs'],
      ['Payroll engine', 'Finance ledger', 'Payroll costing journal by company and cost centre', 'Payroll sign-off', 'Payroll accounting', 'Tie journal totals to the payroll register and retain the posted journal reference.', 'accounting_journal_event', 'payroll_journal'],
      ['Payroll engine', 'Bank or payment service', 'Approved net-pay instructions', 'Payment release', 'Payroll and treasury', 'Match the payment acknowledgement and rejected items to the approved pay total.', 'settlement_run_event', 'payroll_approve'],
      ['Bank or payment service', 'Treasury and payroll', 'Payment acceptance or rejected item', 'Payment response received', 'Treasury', 'Match each response to the original instruction and resolve unpaid workers before closing the run.', 'review_payment_acknowledgement', 'payroll_approve'],
    ],
  },
  revenue: {
    label: 'CRM, CPQ and PSA', cycle: 'order_to_cash', cycleName: 'Order to cash',
    description: 'Sales owns the opportunity. Professional services automation (PSA) helps delivery estimate and staff the work before signature. Configure, price, quote (CPQ) turns the agreed scope into a commercial offer. After signature, delivery and Finance feed the account forecast.',
    stages: ['CRM opportunity', 'PSA estimate', 'CPQ quote', 'PSA project', 'Billing and ledger'],
    exchanges: [
      ['CRM', 'PSA estimating', 'Opportunity ID, scope, target start date and probability', 'Services scoping requested', 'Account executive', 'Keep the opportunity linked to the estimate and flag tentative demand to staffing.', 'opportunity_event'],
      ['PSA estimating', 'CRM and CPQ', 'Role mix, effort, cost, available start date and margin', 'Delivery reviews the estimate', 'Delivery lead and deal desk', 'Reprice or rescope until the estimate version, proposed dates and approved quote agree.', 'quote_event'],
      ['CPQ', 'Contract management', 'Accepted quote lines, discounts and terms', 'Quote accepted', 'Commercial operations', 'Match the accepted quote version and price approval to the contract.', 'customer_contract_event'],
      ['Contract management', 'PSA project', 'Signed scope, approved fees, milestones and project baseline', 'Signature and delivery acceptance', 'Project manager', 'Reconcile the signed terms to the project baseline and any existing early-start costs. Resource Management confirms bookings against available capacity.', 'convert_opportunity_project_to_project'],
      ['PSA project', 'CRM', 'Milestone status, delivery risk and proposed scope changes', 'Project review or change request', 'Project manager and account owner', 'Review the account forecast and raise a linked change or expansion opportunity when there is new commercial scope.', 'opportunity_event'],
      ['PSA project', 'Billing and receivables', 'Approved time, expenses and completed milestones', 'Billing cut-off', 'Project accountant', 'Reconcile billable actuals with contract limits and trace each invoice line to its source.', 'customer_invoice_proposal_event', 'customer_invoicing'],
      ['Contract management', 'Billing and receivables', 'Billing milestones, dates and amounts', 'Contract activated or amended', 'Billing operations', 'Compare the invoice proposal with the agreed billing schedule.', 'customer_invoice_proposal_event', 'customer_invoicing'],
      ['Billing and receivables', 'Finance ledger', 'Invoice accounting and receivable postings', 'Invoice posted', 'Financial accounting', 'Reconcile receivables with the ledger and follow up any posting exceptions.', 'customer_invoice_event', 'customer_invoicing'],
      ['Bank and remittance', 'Accounts receivable', 'Customer receipt, invoice reference and unapplied cash', 'Bank statement or remittance received', 'Cash application team', 'Apply receipts to open invoices and send unidentified cash or disputes to collections.', 'customer_payment_application_event', 'cash_application'],
      ['Contract accounting', 'Finance ledger', 'Earned revenue and contract asset or liability movement', 'Recognition schedule or milestone reviewed', 'Revenue accountant', 'Tie recognised revenue to contract schedules and explain differences from billed amounts.', 'recognize_revenue', 'revenue_rec'],
    ],
  },
  planning: {
    label: 'Planning and budget control', cycle: 'year_end_plan', cycleName: 'Year end and planning',
    description: 'Finance combines booked results with demand and workforce assumptions. Budget holders agree a version, publish limits and revisit the forecast when actual demand or cost changes.',
    stages: ['Ledger and workforce', 'Planning model', 'Approved baseline', 'Budget control'],
    exchanges: [
      ['Finance ledger', 'Planning model', 'Closed actuals by account, period and cost centre', 'Period released for planning', 'Financial planning and analysis', 'Tie the import to the trial balance and explain unmapped accounts.', 'planning_event', 'budget_vs_actual'],
      ['Workforce and PSA', 'Planning model', 'Filled positions, vacancies and forecast demand', 'Headcount or delivery forecast refresh', 'Workforce planner', 'Separate open roles from filled positions and remove requests already staffed.', 'position_budget_event', 'resource_plan'],
      ['Planning model', 'Budget control', 'Approved spend and position limits by version', 'Budget sign-off', 'Budget owner', 'Match totals and effective dates to the signed baseline.', 'assign_plan_as_baseline_event', 'annual_budget'],
      ['Budget control', 'Planning model', 'Exceptions and revised assumptions', 'A request exceeds budget or a variance needs action', 'Budget holder', 'Record the decision and keep the original budget alongside the revised forecast.', 'budget_amendment_event', 'reforecast'],
    ],
    evidence: [
      ['Workday Adaptive Planning', 'Workday documents ERP actuals feeding plans and headcount plans being published to HCM.', 'https://doc.workday.com/admin-guide/en-us/workday-feature-descriptions/workday-adaptive-planning/reference--workday-adaptive-planning-product-areas.html'],
      ['Dynamics 365 forecast to plan', 'Microsoft describes how demand and supply planning connect with other business processes.', 'https://learn.microsoft.com/en-us/dynamics365/guidance/business-processes/forecast-to-plan-overview'],
    ],
  },
  people: {
    label: 'Recruiting, HR and identity', cycle: 'access_governance', cycleName: 'Access and change governance',
    description: 'Recruiting owns the application and offer. HR confirms the worker, position and effective dates. Identity operations use those decisions to grant, change and remove access. Payroll uses the same approved employment changes.',
    stages: ['Recruiting', 'Core HR', 'Identity directory', 'Business applications'],
    exchanges: [
      ['Recruiting', 'Core HR', 'Accepted offer, position and start date', 'Hire approved', 'Recruiter and HR operations', 'Resolve returning workers before creating a new worker record.', 'hire', 'onboarding'],
      ['Core HR', 'Identity directory', 'Worker ID, manager, role and effective dates', 'Hire or job change takes effect', 'Identity operations', 'Match the worker to one identity and review retained access after transfers.', 'change_job', 'access_review'],
      ['Identity directory', 'Core HR', 'Assigned work email and username', 'Account provisioned', 'Identity operations', 'Check writeback against the worker ID and route failed matches for review.', 'onboarding', 'onboarding'],
      ['Core HR', 'Identity and payroll', 'Termination date and outstanding pay inputs', 'Termination approved', 'HR operations', 'Verify access removal and final-pay acceptance independently.', 'termination', 'leaver'],
    ],
    evidence: [
      ['Workday HCM and Microsoft Entra', 'Microsoft documents HR-driven provisioning for hires, transfers and leavers and the return of IT-managed contact details.', 'https://learn.microsoft.com/en-us/entra/id-governance/scenarios/provision-workday-to-active-directory'],
      ['Microsoft Entra writeback', 'Writeback scope and attribute mappings determine which identity fields return to Workday.', 'https://learn.microsoft.com/en-us/entra/identity/saas-apps/workday-writeback-tutorial'],
    ],
  },
  purchasing: {
    label: 'Purchasing, suppliers and payments', cycle: 'procure_to_pay', cycleName: 'Weekly procure to pay',
    description: 'A buyer authorises the order, the receiver confirms delivery, accounts payable matches the invoice, and Treasury releases payment. A price or quantity mismatch returns to its owner before release.',
    stages: ['Purchasing', 'Supplier network', 'Receiving and payables', 'Treasury and bank'],
    exchanges: [
      ['Purchasing', 'Supplier network', 'Approved purchase order and line references', 'Order issued', 'Buyer', 'Match supplier confirmation to the latest order revision.', 'purchase_order_issue_event'],
      ['Receiving', 'Accounts payable', 'Receipt quantity or accepted service against the order', 'Goods or services accepted', 'Receiver', 'Compare receipt, order and invoice at line level.', 'receipt', 'ap_cutoff'],
      ['Accounts payable', 'Buyer or receiver', 'Invoice hold and disputed line', 'Price or quantity falls outside tolerance', 'Accounts payable', 'Trace the corrected receipt, revised invoice or authorised override before release.', 'supplier_accounts_match_exception_override_event', 'ap_cutoff'],
      ['Treasury', 'Bank or payment service', 'Approved supplier payment batch', 'Payment released', 'Treasury', 'Reconcile acknowledgements and returned payments to the settlement run.', 'settlement_run_event', 'payment_release'],
    ],
    evidence: [
      ['SAP Business Network', 'SAP documents how ERP validates supplier invoices using purchase orders and shipment or receipt references.', 'https://help.sap.com/docs/sisgw/sap-ariba-cloud-integration-gateway-overview-guide/invoice'],
      ['Workday Procurement', 'Workday describes matching the order, receipt and invoice before payment.', 'https://www.workday.com/en-gb/topics/erp/procurement.html'],
    ],
  },
  projects: {
    label: 'Staffing, project delivery and margin', cycle: 'project_to_profit', cycleName: 'Weekly project delivery',
    description: 'Delivery forecasts demand before signature and turns the authorised scope into a staffed project. A limited early start needs its own approval, cost ceiling and expiry. Approved work feeds project accounting and billing. The project manager compares actual cost and remaining effort to the baseline and sends changes back to staffing or Sales.',
    stages: ['Contract and estimate', 'PSA project', 'Resource and time management', 'Project accounting'],
    exchanges: [
      ['CRM and contracts', 'PSA project', 'Signed scope, fees, roles and milestones', 'Delivery accepts the engagement', 'Delivery lead', 'Match the project budget to the signed estimate and fee basis.', 'create_project', 'project_review'],
      ['PSA project', 'Resource management', 'Role, skills, dates and allocation', 'Resource request approved', 'Resource manager', 'Match booked hours to demand and return capacity gaps to the project manager.', 'project_resource_request', 'resource_plan'],
      ['Time and expenses', 'Project accounting', 'Approved hours and expenses by project and task', 'Time approval or expense approval', 'Project accountant', 'Reconcile approved entries to cost and billable actuals.', 'review_project_time', 'time_approval'],
      ['Project accounting', 'Project manager and Sales', 'Margin variance and estimate to complete', 'Weekly project review', 'Project manager', 'Reconcile actual plus remaining cost to the forecast and route additional scope for commercial approval.', 'maintain_project_plan', 'project_review'],
    ],
    evidence: [
      ['Dynamics 365 Project Operations', 'Approved project transactions generate actuals. Billing treatment depends on the contract model.', 'https://learn.microsoft.com/en-us/dynamics365/project-operations/actuals/actuals-overview'],
      ['Certinia Services Estimator', 'An opportunity estimate can generate resource requests and supply the starting detail for a PSA project.', 'https://help.certinia.com/main/2026.1/Content/ServicesEstimator/Overview.htm'],
    ],
  },
  assets: {
    label: 'Fixed assets and maintenance', cycle: 'month_end_close', cycleName: 'Month-end close',
    description: 'Procurement supplies acquisition cost. Finance maintains the asset book and depreciation. Operations maintains the physical asset and reports moves or disposal so that the register and ledger follow what happened on site.',
    stages: ['Payables or capital project', 'Fixed asset register', 'Depreciation and disposal', 'Finance ledger'],
    exchanges: [
      ['Payables or capital project', 'Fixed asset register', 'Eligible cost, acquisition reference and in-service date', 'Finance accepts capitalisation', 'Asset accountant', 'Tie cost to the source and ensure an existing asset was not added twice.', 'asset_registration_event', 'depreciation'],
      ['Maintenance system', 'Fixed asset register', 'Asset tag, location and disposal evidence', 'Custodian reports transfer or retirement', 'Asset custodian and accountant', 'Match the physical asset to the book and approve its effective retirement date.', 'asset_disposal_event', 'depreciation'],
      ['Fixed asset register', 'Finance ledger', 'Depreciation, accumulated depreciation and disposal entries', 'Asset period processed', 'Asset accountant', 'Reconcile movements and closing book values to control accounts.', 'depreciate_assets', 'subledger_tieout'],
    ],
    evidence: [
      ['Oracle Fusion Cloud Assets', 'Oracle documents payables additions to the asset book and the resulting ledger accounting.', 'https://docs.oracle.com/en/cloud/saas/financials/25b/faalm/using-assets.pdf'],
      ['IBM Maximo and SAP', 'IBM documents the exchange of cost objects, accounts and journals between maintenance and finance.', 'https://www.ibm.com/docs/en/maximo-sap-con/7.6.1?topic=applications-financial-integration'],
    ],
  },
  close: {
    label: 'Financial close and consolidation', cycle: 'month_end_close', cycleName: 'Month-end close',
    description: 'Controllers bring subledgers and bank activity into the close, resolve differences with source owners, then consolidate signed-off entity balances. Released actuals become the starting point for planning.',
    stages: ['Subledgers and bank', 'Ledger and reconciliation', 'Group consolidation', 'Reporting and planning'],
    exchanges: [
      ['Operational subledgers', 'Finance ledger', 'Posting batches and control totals', 'Subledger cut-off', 'Financial accountant', 'Tie payables, receivables, assets and payroll to their control accounts.', 'accounting_journal_event', 'subledger_tieout'],
      ['Bank', 'Cash reconciliation', 'Statement lines, references and balances', 'Statement available', 'Cash accountant', 'Match cash entries and assign unmatched items to owners.', 'bank_reconciliation', 'bank_rec'],
      ['Close management', 'Source owner', 'Unexplained difference and supporting references', 'Reconciliation fails review', 'Account owner', 'Correct the source or post an approved adjustment and recertify the balance.', 'account_certification_event', 'account_certification'],
      ['Entity ledgers', 'Group consolidation', 'Trial balances and intercompany positions', 'Entity sign-off', 'Group controller', 'Review translation, partner differences and eliminations before releasing group results.', 'consolidation', 'consolidation'],
      ['Finance ledger', 'Planning model', 'Released period actuals', 'Close approved', 'Financial planning and analysis', 'Match the forecast opening position to the approved ledger version.', 'period_close_event', 'budget_vs_actual'],
    ],
    evidence: [
      ['Workday Financial Management', 'Workday documents account certification, trial balance import, currency translation and intercompany eliminations.', 'https://doc.workday.com/admin-guide/en-us/workday-feature-descriptions/workday-financial-management/future--close-and-consolidate.html'],
      ['BlackLine Financial Close', 'BlackLine provides account reconciliation and matches transaction data from ERP, banks and operational systems.', 'https://www.blackline.com/products/financial-close/'],
    ],
  },
};

export const landscapeForChain = {
  p2perf: 'planning', h2r: 'people', p2p: 'purchasing', p2pr: 'projects',
  q2c: 'revenue', a2r: 'assets', r2r: 'close',
};

// Each link appears at both ends, with the same business object and direction.
export const chainExchanges = [
  ['planning', 'people', 'Approved headcount and position budgets'],
  ['planning', 'purchasing', 'Approved spend limits'],
  ['people', 'payroll', 'Effective-dated hires, changes and leavers'],
  ['people', 'projects', 'Worker availability, skills and time off'],
  ['payroll', 'close', 'Payroll costing and settlement totals'],
  ['revenue', 'projects', 'Signed scope, fees and tentative resource demand'],
  ['projects', 'revenue', 'Billable actuals, delivery risks and change requests'],
  ['projects', 'planning', 'Forecast demand and expected project margin'],
  ['purchasing', 'assets', 'Capital purchases ready for registration'],
  ['purchasing', 'close', 'Payables, receipt accruals and payment batches'],
  ['assets', 'close', 'Depreciation and disposal postings'],
  ['revenue', 'close', 'Receivables, receipts and recognised revenue'],
  ['close', 'planning', 'Released actuals for variance review and reforecast'],
];
