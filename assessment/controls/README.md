# Finance control checks over a tenant capture (ASM-016)

Runs security and business process control checks over a read-only capture of a tenant's configuration (domain permissions, business process security policies, business process definition steps). Every finding cites the file and line it came from, and every check states what the capture cannot show.

```sh
python3 assessment/controls/engine.py assessment/packs/controls.json <capture_dir> > results.json
python3 assessment/controls/report.py results.json md > report.md
python3 assessment/controls/report.py results.json html > report.html   # 'fragment' for an Artifact page
python3 -m pytest tests/test_controls.py                                 # synthetic capture in tests/fixtures/controls_capture
```

## Checks (packs/controls.json)

| Id | Catalogue | What it finds | Coverage |
|---|---|---|---|
| CTL-SEC-01 | SEC-01 | A group that can both record (supplier invoice, ad hoc payment) and pay (settlement) | partial |
| CTL-SEC-03 | SEC-03 | Processes with more than 10 initiating groups | full |
| CTL-SEC-05 | SEC-05 | Admin or implementer groups with change rights on money domains | partial (no member counts) |
| CTL-BP-04a | BP-04 | Money processes whose definition has no approval step | partial |
| CTL-BP-04b | BP-04 | A group that can start and approve the same money process | partial (policy level) |
| CTL-BP-04c | BP-04 | Approval steps that only fire on a condition: listed as "needs autonomy policy", never a finding until SEC-002 sets the limits | partial |
| CTL-PLT-06 | PLT-06 | Change control on configuration | not answerable (no audit trail captured) |

Rules are SQL over the loaded tables (`domain_permissions`, `bp_policies`, `bp_definition_steps`, `security_groups`, plus `bp_group`, the policy group lists in long form). Thresholds and the lists of money processes and domains are `params` in the pack; `{name}` in the SQL is replaced by the param, lists become a regex alternation. A check whose coverage is partial reports `partial` instead of green, and `not_answerable` checks do not run.

Real captures and their results stay out of this repository and the public site (keep them in the private project files) until the owner says they may be shown.
