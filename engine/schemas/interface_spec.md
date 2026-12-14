# Interface Spec Model (ISM)

Every supplier specification (PDF, spreadsheet, OpenAPI, XSD, sample file) is first turned into one
`spec.yaml` in this shape. Everything downstream (mapping, FDD, TDD, build, tests) reads only this file,
so a new supplier means a new `spec.yaml`, not new code.

```yaml
spec_id: papdis-1.1                 # kebab-case, unique
supplier:
  name: "PAPDIS (UK pension providers)"
  standard: "Payroll and Pension Data Interface Standard"
  version: "1.1"
  source_url: "https://..."         # where the public spec lives
  source_notes: "what was read, what was assumed"
direction: outbound                 # outbound = Workday -> supplier; inbound = supplier -> Workday
business_purpose: "one paragraph"
domain: payroll | benefits | identity | banking | time | finance | other
format:
  type: csv | fixed | json | xml
  delimiter: ","                    # csv only
  quote: '"'
  header_row: true                  # csv: first row holds field names
  encoding: utf-8
  line_ending: crlf | lf
  root: "Resources"                 # json/xml: container element; xml may give a path (Document/CstmrCdtTrfInitn)
  namespace: "urn:..."              # xml: default namespace of every element (FIN-012)
  xsd: iso20022/pain.001.001.09.xsd # xml: published schema under engine/schemas/ the validator applies first
  json_schema:                      # json: a committed supplier schema under engine/schemas/, applied after the spec's checks (HR-010)
    file: xero/payroll-uk.extract.json
    sha256: "..."                   # of that file; a different file is an error
    parts: {employee: Employee}     # key of each record: schema component (#/$defs/...)
    not_held: [employee.title]      # required by the supplier, not held by the source: counted in the report, not failed
transport:
  method: sftp | https_api | email | portal_upload
  frequency: "per pay period"
  file_name_pattern: "..."          # may use {date:YYYYMMDD}, {seq}
mode: full | delta | full_with_changes
delta:                              # outbound, optional (INT-005): how `ie.host --state` sends only what changed
  key: external_id                  # detail field naming one record across runs (never blank, never repeated)
  leaver:                           # sent for a key delivered last run and gone from this extract
    keep: [external_id, user_name]  # fields sent with the values delivered last time (the key always is)
    set: {active: "false"}          # fields sent with these values; every other extract field is blank
money:                              # outbound, optional (INT-017): pay, pension or payment files tie to a source total
  control_source: pay_results       # pay_results | payment_run | ledger_control | payroll_export: where --control's figures come from
  amounts: [employer_contributions_amount]   # detail decimal/integer fields whose totals must equal the source's
  period: [employer_id, pay_period_end]      # launch parameters naming one period's file (released once)
context:                            # facts the layout can't show; inbound specs name their target here (INT-009)
  target_operation: Absence_Management.Enter_Time_Off   # one of knowledge/inbound_operations.yaml
control:                            # inbound only, required: the supplier's own count and total for each file
  sidecar: "{file}.ctl"             # where they arrive
  count_key: records                # key holding the row count
  total_key: total_hours            # key holding the control total
  total_of: hours                   # detail field the control total sums
population:
  description: "who is included"
  rules: ["active employees in the pension scheme", "..."]
records:                            # one entry per record type (header, detail, trailer, or the JSON resource)
  - id: detail
    name: "Employee record"
    occurs: once | per_worker | per_worker_per_period
    xml_element: GrpHdr             # xml: the record's element (default: its id)
    xml_parent: PmtInf              # xml: written inside this once-record's element, which comes earlier in the spec
    fields:
      - id: forename                # snake_case, unique within record
        name: "Forename1"           # exactly as the supplier names it
        seq: 12                     # column order (csv) or element order
        position: {start: 1, length: 10}   # fixed width only: start must follow on from the field before
        pad: zero                   # fixed width: numbers right-aligned in zeros (default: left-aligned, spaces)
        json_path: "name.givenName"        # json only
        xml_path: "Amt/InstdAmt/@Ccy"      # xml only: element path under the record; a last step @name is an attribute
        type: string | integer | decimal | date | datetime | boolean | enum
        max_length: 50
        format: "YYYY-MM-DD"        # date/number format the supplier wants
        required: M | C | O         # mandatory, conditional, optional
        condition: "only when ..."  # for C
        allowed:                    # enum values the supplier accepts
          - {code: "M", meaning: "Male"}
        default: ""                 # value to send when source is blank
        description: "supplier's own words"
        concept: person.legal_first_name   # optional hint into knowledge/concepts.yaml
```

Rules:
- Keep the supplier's field names and order exactly; put our interpretation in `description` or `concept`.
- One field per supplier field, even if it is a constant or always blank.
- If the spec is ambiguous, record the assumption in `source_notes` rather than guessing silently.
