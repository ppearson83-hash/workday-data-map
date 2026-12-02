// Daily snapshot sources the Tenant Atlas knows by WQL alias (AI-040), from timeline/requests/daily.json: the sources
// read with a fixed alias (no query, no templated filter), with the catalog tables of the same name. A test keeps this
// list in step with daily.json; regenerate the same way when that file changes.
export default [
 {
  "name": "all_security_groups",
  "source": "allSecurityGroups",
  "domain": "security",
  "filter": null,
  "tables": [
   "security_group"
  ]
 },
 {
  "name": "all_domain_security_policies",
  "source": "allDomainSecurityPolicies",
  "domain": "security",
  "filter": null,
  "tables": []
 },
 {
  "name": "domain_security_policies",
  "source": "domainSecurityPolicies",
  "domain": "security",
  "filter": null,
  "tables": []
 },
 {
  "name": "all_constrained_user_proxy_policies",
  "source": "allConstrainedUserProxyPolicies",
  "domain": "security",
  "filter": null,
  "tables": []
 },
 {
  "name": "all_workday_accounts",
  "source": "allWorkdayAccounts",
  "domain": "security",
  "filter": null,
  "tables": [
   "workday_account"
  ]
 },
 {
  "name": "oauth_refresh_tokens",
  "source": "oAuth20RefreshTokenDataSource",
  "domain": "security",
  "filter": null,
  "tables": []
 },
 {
  "name": "business_process_definitions",
  "source": "businessProcessDefinitions",
  "domain": "business_process",
  "filter": null,
  "tables": [
   "business_process_definition"
  ]
 },
 {
  "name": "all_business_process_types",
  "source": "allBusinessProcessTypes",
  "domain": "business_process",
  "filter": null,
  "tables": [
   "business_process_type"
  ]
 },
 {
  "name": "all_integration_systems_audited",
  "source": "allIntegrationSystemsAudited",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "all_certificates",
  "source": "allCertificates",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "integration_events",
  "source": "allIntegrationEvents",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "agent_definitions",
  "source": "allAgentDefinitions",
  "domain": "agents",
  "filter": null,
  "tables": []
 },
 {
  "name": "agent_registrations",
  "source": "allAgentRegistrations",
  "domain": "agents",
  "filter": null,
  "tables": []
 },
 {
  "name": "companies",
  "source": "companies",
  "domain": "finance_setup",
  "filter": null,
  "tables": [
   "company"
  ]
 },
 {
  "name": "cost_centers",
  "source": "costCenters",
  "domain": "finance_setup",
  "filter": null,
  "tables": [
   "cost_center"
  ]
 },
 {
  "name": "ledger_accounts",
  "source": "ledgerAccounts",
  "domain": "finance_setup",
  "filter": null,
  "tables": [
   "ledger_account"
  ]
 },
 {
  "name": "currencies",
  "source": "currencies",
  "domain": "finance_setup",
  "filter": null,
  "tables": [
   "currency"
  ]
 },
 {
  "name": "suppliers",
  "source": "suppliers1",
  "domain": "finance_setup",
  "filter": "dataSourceFilter = defaultFilter",
  "tables": []
 },
 {
  "name": "all_active_employees",
  "source": "allActiveEmployees",
  "domain": "people",
  "filter": null,
  "tables": [
   "worker"
  ]
 },
 {
  "name": "all_terminated_employees",
  "source": "allTerminatedEmployees",
  "domain": "people",
  "filter": null,
  "tables": [
   "worker"
  ]
 },
 {
  "name": "scheduled_future_reports_with_exceptions",
  "source": "scheduledFutureReportsWithExceptions",
  "domain": "health",
  "filter": null,
  "tables": []
 },
 {
  "name": "scheduled_future_eibs_with_exceptions",
  "source": "scheduledFutureEIBsWithExceptions",
  "domain": "health",
  "filter": null,
  "tables": []
 },
 {
  "name": "adoption_items",
  "source": "allAdoptionItems",
  "domain": "agents",
  "filter": null,
  "tables": []
 },
 {
  "name": "api_activity_monthly",
  "source": "PCCActivityMonthlyTotalAPICount",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "api_activity_top10_names",
  "source": "APIActivityReport_Top10APINames",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "api_activity_top10_requests",
  "source": "APIActivityReportTop10APIRequests",
  "domain": "integration",
  "filter": null,
  "tables": []
 },
 {
  "name": "functional_areas",
  "source": "allFunctionalAreas",
  "domain": "usage",
  "filter": null,
  "tables": [
   "functional_area"
  ]
 },
 {
  "name": "adoption_items_history",
  "source": "allAdoptionItemsHistorical",
  "domain": "usage",
  "filter": null,
  "tables": []
 },
 {
  "name": "agent_sessions_by_day",
  "source": "countOfAgentSessionsByDay",
  "domain": "agents",
  "filter": null,
  "tables": []
 },
 {
  "name": "agent_skill_invocations",
  "source": "allAgentSkillInvocationsByUniqueUser",
  "domain": "agents",
  "filter": null,
  "tables": []
 }
];
