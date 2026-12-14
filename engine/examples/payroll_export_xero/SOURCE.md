# Period payroll export source

- **Provider format:** Xero Payroll UK, version 21.0.0 of its published OpenAPI document. Each employee record holds
  the parts of Xero's `Employee`, `Employment` and `SalaryAndWage` objects that the HR record is the source for, under
  the keys `employee`, `employment` and `salaryAndWages`, and each part is validated against the committed extract of
  Xero's schema (`engine/schemas/xero/`, see its SOURCE.md) on every build and before every file is written.
- **Why Xero:** its schema is published under the MIT licence, so a copy can be committed and checked against. PAPDIS
  (already an example here) is the file payroll sends to a pension provider, the other direction.
- **What is ours, not Xero's:** Xero has an employee API, not a period file. The `employees` array, the pay period,
  the export version, the control totals (employees, starters, leavers, total annual base pay), the list of what
  changed since the last file and the next-period section are our envelope. They live in the core's locked export
  record (`payroll_export_version`, core migration 0074) and in the export report `python3 -m ie payroll-export`
  writes beside the run inputs (`report.json`, `report.md`), not in the file.
- **Input:** `payroll_export_plan(company, month)` from the core; the contract is in `engine/ie/payroll_export.py`. It
  is read from the people analytics functions (`rpt_headcount_on`, `rpt_movements_between`), so the control totals
  are the reported headcount and movements of the period.
- **Required by Xero, not held by HR:** `title`, `address`, `niCategories` and `numberOfUnitsPerWeek`. They are
  listed in the spec (`format.json_schema.not_held`), counted in every validation report and named in every export
  report. A new employee needs them set in Xero. The home address is held by the core, but a payroll administrator
  has no grant on contact data, so sending it is a decision for the owner, not a default here.
- **Gender:** Xero takes `M` or `F`. The core's legal sex can also be `x` or not known; those are sent blank and
  listed (decision register DEC-001). Gender identity is never read.
- **Not in this slice:** bank details and the National Insurance number (they come with the bank wall and read
  logging in slice 2), absence, payslips coming back.
- **Delivery:** the file is written to disk. Nothing here calls Xero; a host step that posts each record is not built.
- **Test data:** synthetic names from the engine's fixed list, example.com addresses; dates of birth are masked in the
  committed test output.
