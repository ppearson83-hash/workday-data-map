# Xero Payroll UK schema extract (committed)

The payroll export (HR-010, `engine/examples/payroll_export_xero`) checks every record against Xero's own published
definitions. `payroll-uk.extract.json` holds the component schemas the export sends parts of, and nothing else.

- **What:** the components `Employee`, `Employment` and `SalaryAndWage` of the Xero Payroll UK OpenAPI document,
  version 21.0.0, and the components they refer to (`Address`, `Contracts`, `ContractType`,
  `DevelopmentalRoleDetails`, `EmploymentStatus`, `NICategory`, `NICategoryLetter`).
- **Where from:** `xero-payroll-uk.yaml` in github.com/XeroAPI/Xero-OpenAPI at commit
  `154bf85f474d233d4d65d224690774e5e2504b95`, sha256
  `3443def67dde52c7c6b6da3a591e58a6590aaf63248a34d3b31e75a10ecf5298` (read 2026-12-13). Both are pinned in `extract.py`.
- **Changed:** two mechanical things only, so that a JSON Schema validator reads it: `#/components/schemas/X` references
  became `#/$defs/X`, and the OpenAPI-only keys `example`, `x-is-date`, `x-is-datetime` and `deprecated` were dropped.
  Property names, types, formats, code lists and required lists are Xero's. `python3 engine/schemas/xero/extract.py`
  downloads the pinned file and fails if the committed extract differs from what it gives; `--write` rewrites it.
- **Licence:** MIT, copyright (c) 2017 Xero Developer API (the repository's LICENSE file). The extract is third-party
  material under that licence, not covered by this repository's Apache 2.0 licence, and not Workday-derived
  (`security/rights/register.csv`, F-XERO-SCHEMA).
- **Pinned twice:** the spec names the extract's own sha256 (`format.json_schema.sha256`), and `engine/ie/validate.py`
  refuses to validate against a file that does not match it. A new Xero version is a reviewed change to `extract.py`,
  the extract and the spec.
- **Not checked against a Xero organisation.** The schema says what a request body may hold; it does not say what a
  given organisation's settings accept (pay calendars, earnings rates, NI categories). Before first use, post the
  synthetic file to a Xero demo company.
