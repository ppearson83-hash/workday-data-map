# Finance control checks over a tenant capture (ASM-016)

Runs security and business process control checks over a read-only capture of a tenant's configuration (domain permissions, business process security policies, business process definition steps). Every finding cites the file and line it came from, and every check states what the capture cannot show.

```sh
python3 assessment/controls/engine.py assessment/packs/controls.json <capture_dir> > results.json
python3 assessment/controls/report.py results.json md > report.md
python3 assessment/controls/report.py results.json html > report.html   # 'fragment' for an Artifact page
python3 -m pytest tests/test_controls.py                                 # synthetic capture in tests/fixtures/controls_capture
```

Workday's own exception audits are imported by a second rule type, NativeAudit: see the last section.

## Checks (packs/controls.json)

| Id | Catalogue | What it finds | Coverage |
|---|---|---|---|
| CTL-SEC-01 | SEC-01 | A group that can both record (supplier invoice, ad hoc payment) and pay (settlement) | partial |
| CTL-SEC-03 | SEC-03 | Processes with more than 10 initiating groups | full |
| CTL-SEC-05 | SEC-05 | Admin or implementer groups with change rights on money domains | partial (no member counts) |
| CTL-BP-04a | BP-04 | Money processes whose definition has no approval step | partial |
| CTL-BP-04b | BP-04 | A group that can start and approve the same money process | partial (policy level) |
| CTL-BP-04c | BP-04 | Approval steps that only fire on a condition: listed as "needs autonomy policy", never a finding until SEC-002 sets the limits | partial |
| CTL-BP-04d | BP-04 | Completed money events with no named approver and no named, versioned rule. Reads `approval_events.csv`, which `own_events.py` exports from this system's own time approvals (PSA-004); rule-completed steps show as controlled | partial |
| CTL-PLT-06 | PLT-06 | Change control on configuration | not answerable (no audit trail captured) |

Rules are SQL over the loaded tables (`domain_permissions`, `bp_policies`, `bp_definition_steps`, `security_groups`, plus `bp_group`, the policy group lists in long form). Thresholds and the lists of money processes and domains are `params` in the pack; `{name}` in the SQL is replaced by the param, lists become a regex alternation. A check whose coverage is partial reports `partial` instead of green, and `not_answerable` checks do not run.

Real captures and their results stay out of this repository and the public site (keep them in the private project files) until the owner says they may be shown.

## NativeAudit: Workday's delivered exception audits as findings (TH-002)

`native_audit.py` is one rule type for every delivered audit. Each row of a report becomes one finding; the status
comes from the health check's own threshold in `backlog/health/checks.json`.

```sh
python3 assessment/controls/native_audit.py assessment/controls/native_audits.json <export_dir> > results.json
python3 -m pytest tests/test_native_audit.py        # synthetic exports in tests/fixtures/native_audits
```

- **Config only** (`controls/native_audits.json`): one entry per check with its reports (`name`, `file`, how it is
  fetched). A new audit is a new entry, never new code. Column headers are matched through alias lists (`columns`;
  case, spaces and underscores ignored). `default_severity` covers reports whose rows carry no severity, and
  `skip_when` drops rows that are not exceptions (a recommendation that is met). It lives beside the rule, not in
  `assessment/packs/`, because it holds no thresholds: each check's threshold is read from `backlog/health/checks.json`,
  where the check's `source` cites it. The ASM-007 benchmark library validates only the packs that set thresholds.
- **Setup object** (ASM-006): a report may name the setup object its rows are about (`setup_object`, an id of
  `kb/library/assessment/setup_objects.csv`, for example `bp_definitions_and_steps` for the Business Process and
  Condition Rule audits). The report record and each of its findings carry it, and `check_stored` refuses any other
  value. Reports with no matching setup object (calculated fields, organisations, Tenant Analyzer) leave it out.
- **Severity**: Critical, Warning and Information (also Info) map to findings of that severity (a
  reference `{descriptor, id}` counts by its descriptor). Any other value
  makes the report unreadable, so a typo or a changed report never passes quietly.
- **Status**: red with 1 or more Critical rows; amber with more Warning rows than the check allows; green otherwise.
  The Warning limit is read from the catalogue's threshold text ("0 Critical and at most N Warning rows"), so the
  pack holds no thresholds. The rule fails loudly if that text changes shape.
- **Error, not red**: a report with no export file, no severity column, unparseable content or a failed read call
  gives `error` with the reason (`detail: ReportUnreadable`). So does a live answer that holds fewer rows than its
  `total` and has no next page. When a check has several reports and one is missing,
  it is `error` too, unless a Critical row was read, which is red whatever the missing report holds.
- **Fix lines**: Workday's solution text is the first fix line (Critical rows first, each text once), then the
  catalogue's `fix_hint`.
- **Stored evidence** (`stored(result)`, and what the command line prints): report names, row counts by severity,
  object ids, hashes of the problem and solution text and the source row. Problem and solution text, object names
  and every other column stay in the session. An object id is kept only when it is a Workday ID; a reference id or
  a display name is stored as a hash. Hashes are keyed (HMAC-SHA-256) with a salt that is new for every run, so an
  employee id or a name cannot be recovered by hashing candidates; pass the same private `salt` to `run_pack` for
  two runs whose findings must be compared, and keep it out of the stored record. `check_stored` rejects any other
  field and any value outside the allowed shapes (pack report names, the rule's own error messages, `file:line`
  source rows), and the tests plant name, bank number and amount columns, and a name inside `reason`, to prove it.
- **Read only**: the module opens files for reading and calls only `tenant_run_report` and `tenant_wql_query`
  (`READ_TOOLS`); any other tool in a pack is refused before it is called.
- **Health score**: `health_results(results)` gives `{check id: {status, detail?}}`, the shape
  `backlog/health/score.py` takes. `error` counts as not tested there.

### Which audits can be fetched live

| Check | Delivered report | How to get the rows |
|---|---|---|
| HC-C-025 | Security Exception Audit | Export (both tabs in one file) |
| HC-C-026 | View Security Health Checkup | Export; column shape not yet confirmed on a real export |
| HC-C-027 | Business Process Exception Audit | Export |
| HC-C-028 | Calculated Field, Report Specific Calculated Field, Condition Rule, Benefits Condition Rule exception audits | Export, one file each |
| HC-C-029 | Organization, Organization Type, Organization Assignment exception audits, Hierarchies with Duplicates | Export, one file each |
| HC-C-030 | Tenant Analyzer Validations, Implementation Task with Data Errors | Export; Tenant Analyzer has no API or WQL source, and its column shape is not yet confirmed |
| HC-D-013 | Journal Entry Exception Audit | Export, all companies in one file |
| HC-D-037 | Payroll Audit Exceptions | Export for now; a WQL source exists but its fields are not confirmed |
| HC-I-019 | Integration Exception Audit | Export |
| HC-I-020 | Scheduled Future EIBs and Reports exception audits | Live: the two WQL sources behind the audits. Rows carry no severity, so each counts as a Warning; owner checks are not done |

The delivered exception audits are task-based reports: they cannot be copied to a custom report or switched on as a
web service, so `run_report` cannot fetch them. The `run_report` path works for a report that is a real report, for
example a customer's own web-service report over the same data; add `live: {tool: "tenant_run_report", args: {owner,
report}}` to the pack entry. Export file names are the `file` value plus `.csv` or `.json` (a `{"rows": [...]}` file
in the shape `run_report` answers also works).

Limits: HC-I-019 and HC-I-020 also run in `health/packs/integration.json` on the private `/health` page with
stand-in queries (message counts, exception row counts). This importer is the Python reference for the audits
themselves and is not wired into that page, which cannot read export files.
