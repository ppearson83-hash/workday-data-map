# Tenant health

Backlog area `tenant-health` (items TH-001 to TH-017 in `backlog/areas/tenant-health.json`).

| File | What it is |
|---|---|
| `checks.json` | Canonical check catalogue v0.2: 87 read-only checks across three pillars (data 37, config 30, integration 20), each with its query (WQL, RaaS, SOAP Get, REST or a native Workday audit), threshold and its source tag (`threshold_basis`), severity, evidence, links to existing ASM/SEC/check_catalogue ids, and why it matters in plain English (`why_it_matters`, `business_risk`, `affected`, `next_step`, `source`, `impact_area`; required, never demo-tenant data, published by `pipeline/health_checks.py`) |
| `checks/*.json` | The raw persona input (CFO, CHRO, CISO, CIO, payroll lead, auditor; 120 checks), every one merged into `checks.json` or listed under `dropped` |
| `governance.json` | The two limits on the catalogue's shape (severity 5 at most 15% of checks, each pillar at least 20%), each with a type, citation and population in the ASM-007 benchmark library format |
| `catalogue_lock.json` | What the catalogue was at its last accepted version: version, fingerprint, every id ever issued and the version history. Written only by `pipeline/health_govern.py --accept` |
| `areas.json` | The canonical split of the catalogue into 12 areas (TH-033): every check id is in exactly one area; each area has a proposal prefix (`P-SEC`, `P-PAY`, ...) that research agents use so they never invent `HC-` ids. `tests/test_health_areas.py` fails when a check is in no area or two |
| `proposals/<area>.json` | Researched checks per area (TH-033): why, data source, threshold and its source, severity, runnable from capture or not. Accepted ones carry their `catalogue_id`; dropped ones say why; the rest are the backlog of checks that need a data source the capture store does not hold |
| `SCORE.md` | Design of the Tenant Health Score (300 to 850, pillar weights, caps, repeat findings, coverage, explanation over time) |
| `score.py` | Reference implementation, stdlib only: `python3 backlog/health/score.py checks.json snap1.json snap2.json` prints the time series with "what moved" |

The brief the agents worked from is `backlog/HEALTH_BRIEF.md`. Tests: `tests/test_health_score.py`.
This folder is not in the publish allow-list (`pipeline/publish.json`), so it never reaches the public site; keep it that way because some checks cite counts from the demo tenant capture (SEC-003). Run results and snapshots never go in the repo.

## Governance (TH-016)

`pipeline/health_govern.py` runs in `pipeline/run.sh` (so in CI, before the catalogue is published) and in
`tests/test_health_govern.py`. It fails when:

| Rule | Fails when |
|---|---|
| `ids` | an id is malformed, duplicated or on the wrong pillar letter; an id in the lock is gone without an entry under `retired` (removed or renumbered); a new id is not above the highest number already issued; a retired id (remembered in the lock as `retired_ids`) is active again or dropped from `retired`; a newly retired id has a `retired_in` other than this `catalogue_version` |
| `personas` | a raw persona check in `checks/*.json` is neither merged (`source_checks`) nor listed under `dropped`, or is both |
| `tables` | a check names a table that is not in `data/tables.parquet` |
| `operations` | a check's query names an operation that is missing from, or not `read_only` in, `data/apis.parquet`; a SOAP check names none; the query type is not WQL, RaaS, SOAP, REST or NativeAudit |
| `shape` | severity 5 is more than 15% of checks, or a pillar is under 20% (limits read from `governance.json`) |
| `basis` | a check has no `threshold_basis` (`type`, `citation`, `population`), or a limit in `governance.json` is uncited |
| `person` | a check has no `output_level` (aggregate, organisation, restricted); its evidence lists people but it is not `restricted`; a restricted check has no `legitimate_reasons` list or no `remediation` with a `contact_role` and the statement that no pay is paused, held or changed on the finding alone (TH-021) |
| `version` | checks, `dropped` or `retired` differ from the lock without a higher `catalogue_version`, or the lock was not updated |

To change the catalogue:

1. Edit `checks.json`. Never delete or renumber a check: move its id to `retired` as
   `{id, retired_in, reason, source_checks, replaced_by}`. A new check takes the next free number of its pillar.
2. Raise `catalogue_version`.
3. Run `python3 pipeline/health_govern.py --accept` (it refuses a change without a higher version), then
   `pipeline/run.sh`, then `UPDATE_HEALTH_FIXTURES=1 python -m pytest tests/test_health_score.py` and review the diff.
4. Commit `checks.json`, `catalogue_lock.json` and the rebuilt files together.

The higher version is what restates history: the score refuses to compare runs across catalogue versions until
the earlier one is restated (`restate`, SCORE.md), and `/health` marks those points as restated.

Limits of the check: operation names are found by matching words in `query.source` and `query.logic` against the
operations list, which holds SOAP operations only, so REST paths and report names are not verified. The type in
`threshold_basis` is that of the first source cited; where the citation gives no number, the amber and red
cut-offs are practitioner judgement. The lock is a committed file, so a reviewer should question any hand edit to it.
