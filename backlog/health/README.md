# Tenant health

Backlog area `tenant-health` (items TH-001 to TH-017 in `backlog/areas/tenant-health.json`).

| File | What it is |
|---|---|
| `checks.json` | Canonical check catalogue v0.1: 87 read-only checks across three pillars (data 37, config 30, integration 20), each with its query (WQL, RaaS, SOAP Get, REST or a native Workday audit), threshold, severity, evidence, links to existing ASM/SEC/check_catalogue ids, and why it matters in plain English (`why_it_matters`, `business_risk`, `affected`, `next_step`, `source`, `impact_area`; required, never demo-tenant data, published by `pipeline/health_checks.py`) |
| `checks/*.json` | The raw persona input (CFO, CHRO, CISO, CIO, payroll lead, auditor; 120 checks), every one merged into `checks.json` or listed under `dropped` |
| `SCORE.md` | Design of the Tenant Health Score (300 to 850, pillar weights, caps, repeat findings, coverage, explanation over time) |
| `score.py` | Reference implementation, stdlib only: `python3 backlog/health/score.py checks.json snap1.json snap2.json` prints the time series with "what moved" |

The brief the agents worked from is `backlog/HEALTH_BRIEF.md`. Tests: `tests/test_health_score.py`.
This folder is not in the publish allow-list (`pipeline/publish.json`), so it never reaches the public site; keep it that way because some checks cite counts from the demo tenant capture (SEC-003). Run results and snapshots never go in the repo.
