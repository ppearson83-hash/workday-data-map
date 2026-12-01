# PSA knowledge base - shared conventions
Goal: blueprint for a free-to-run, AI-native PSA (Professional Services Automation) system, derived from Workday.
Chain to capture: data object -> business process -> API (web service op) -> security domain/group.
Inputs: source/psa_catalog.csv (4,630 columns; scope=psa_core for 112 PSA tables, shared_context for 32 shared tables like worker/customer/company).
  Columns: scope, Catalog, Schema, Table, Business Object for Table, Table Domain(s), Column, Fully Qualified Column Identifier,
  Field for Column, Data Type, Field Description, Column Domain(s), Key, Reference Table(s), ... Multi-values joined by " | ".
  source/full_catalog_flat.csv = all 1,250 tables (multi-values separated by blank lines inside cells).
IDs to use everywhere (join keys between files):
  table ids = catalog snake_case table name (e.g. customer_contract_line)
  bp ids    = snake_case of Workday BP name (e.g. customer_contract_event)
  op ids    = <Service>.<Operation> (e.g. Resource_Management.Put_Project)
  domain ids= exact Workday security domain name (e.g. "Process: Project Billing - View")
Subdomains: projects, project_planning, resource_management, time_tracking, project_costing, billing, customer_contracts, revenue_recognition, project_expenses, setup.
Rules: paraphrase Workday docs, never copy wholesale. Mark every fact with source = catalog | workday_docs | public_api_directory | inferred.
/mnt/project-files is a network mount: write only in your own subfolder, re-read files ~10s after writing.
