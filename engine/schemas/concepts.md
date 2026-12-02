# Concept library (knowledge/concepts.yaml)

A concept is a business meaning that integration specs ask for again and again (legal first name,
national insurance number, date of hire, pensionable pay...). The resolver maps each spec field to a concept
(by hint, name, synonyms or description), then the concept to Workday sources from the data map.
Concepts are the reusable part: once "national id (UK NINO)" is mapped, every future supplier spec that asks for it
resolves for free.

```yaml
person.legal_first_name:
  label: "Legal first name"
  group: person | worker | pension | job | org | address | contact | compensation | payroll | benefits | time | bank | identity | other
  type: string
  synonyms: [forename, forename1, first name, given name, givenname, firstname]   # lower-case, matched against field name and description
  workday:
    # best source first. table/column must exist in data/columns.parquet (workday_core catalog)
    - table: worker
      column: legal_name_first_name
      raas_field: "Legal Name - First Name"     # field name as a report writer sees it (usually == catalog 'field')
      ws_path: "Get_Workers/Response_Data/Worker/Worker_Data/Personal_Data/Name_Data/Legal_Name_Data/Name_Detail_Data/First_Name"
      confidence: high | medium | low
      calculated_field: "CF_Name: what it derives"   # optional: a derivation on top of the column (the report column is the CF)
  read: []                       # sources outside the core catalog, used only when no `workday` source exists (below)
  transform: [{op: remove_chars, chars: " "}]   # optional machine ops (see ie/transforms.py), applied before spec-derived ops
  transform_hint: "trim; uppercase if supplier needs it"
  notes: "edge cases: multiple nationalities, preferred vs legal..."
```

## Sources outside the core catalog (`read:`, INT-010)

Pay result lines, UK auto-enrolment status and benefit election detail are stubs or absent in the core catalog. A concept
for them leaves `workday: []` and names where the value is read instead. The resolver uses the first `read` entry when no
`workday` entry resolves, and flags the field "outside the core catalog; build and confirm in tenant".

```yaml
pension.employer_contribution_amount:
  workday: []
  read:
  - object: Payroll Result Line                      # the business object (also shown as the report path)
    operation: Payroll/Get_Payroll_Results           # service/operation that returns it, and/or
    report: "Custom report on Payroll Results ..."   # how a report writer reads it
    op_id: payroll_get_payroll_results               # must exist in data/apis.parquet (tests/test_concepts_read.py)
    ws_path: Get_Payroll_Results_Response/Response_Data/Payroll_Result/Payroll_Result_Data/Result_Line_Amount
    calculated_field: "CF_Pension_ER_Amount: sum of ... deduction codes {employer_pension} ..."
    selector: employer_pension                       # role filled from decisions.yaml selectors
    service_version: v45.0                           # version of the public definition the path was read from
    source_tag: public_api_directory                 # or workday_docs; never a tenant response
    security_domain: "Reports: Pay Calculation Results for Worker (Results)"
    class: compensation                              # used when the crosswalk does not know the domain
    confidence: medium
```

- `{role}` in a calculated field is the tenant's own codes (pay components, pay accumulations). An integration lists them
  in `decisions.yaml` under `selectors: {role: [codes]}`; a role with no codes stays visible and is flagged for review.
- `class` is a fallback: when the domain is in `security/sensitivity/domain_classes.csv` the crosswalk wins, and a decision
  may raise the class but never lower it.
- A domain name the catalog does not hold is inferred (for example the Payroll GBR company-specific domain, by the pattern
  of the AUS, CAN and USA ones); confirm it in the tenant before granting it.
