# Security policy (published)

| Document | Data |
|---|---|
| [Autonomy policy (SEC-002)](autonomy-policy.md): what an agent may do with each command; enforced by the database with ceilings and kill switches (SEC-006) | `autonomy/` (policy.json, commands.csv, rules.csv, ceilings.csv, agents.csv, workday_write_ops.csv), `/blueprint/core/migrations/0024_autonomy_guard.sql`, `/mcp/act/test/autonomy.test.mjs` |
| [Sensitivity register (SEC-004)](sensitivity/README.md): one class for every target column, Workday domains mapped to classes | `sensitivity/` (register.csv, domain_classes.csv) |
| [Real people out of sample files (SEC-022)](pii/README.md): the check every sample passes before a model reads it | `pii/detect.py`, `pii/engine_clearances.json` |
| [Sessions and scope (SEC-026)](../mcp/LIVE.md#sessions-and-scope-sec-026): read-only sign-in by default, write as a separate consented grant, a sealing key of its own, one session ended at a time | `mcp/live.js`, `mcp/sessions.js`, `worker/index.js`, `mcp/test/live.test.js` |
| [Write ledger (SEC-025)](../mcp/LIVE.md#write-ledger-sec-025): an append-only record of every live tenant write, by pseudonymous person and agent | `mcp/ledger.js`, `worker/index.js`, `tests/test_write_ledger.py` |
| [Gate every tenant pull (SEC-020)](pull_gate/RUNBOOK.md): a Get-only domain list per check pack (assessment or tenant health, SEC-033), one pinned tenant, the staff notice issued first, a signed pull record, no standing credential | `pull_gate/` (pull_plan.py, pull_gate.py, pull_notice.py, pull_record.py, pull_scan.py), `tests/test_pull_gate.py` |
| [Pay equity as a sealed job (SEC-021)](sealed_run/README.md): the written exception to SEC-010, pseudonymous rows under the customer's key, a purged short-lived row store, aggregates only, reruns that could be subtracted refused or merged | `sealed_run/sealed_run.py`, `tests/test_sealed_run.py` |
| [Workflows that hold tenant credentials (SEC-032, SEC-034)](workflows/README.md): branch code runs without secrets; every credential run is main's code in the main-limited environment tenant-write | `.github/workflows/{tenant-build,capture,migrate}*.yml`, `tenant-daily.yml`, `.github/scripts/handoff.py`, `tests/test_write_workflows.py` |
| [Rights to publish (SEC-019)](rights/README.md): every source and file group has a row with its origin, terms and a publish, rewrite or withdraw decision; nothing is cleared for commercial use before a legal sign-off | `rights/register.csv`, `rights/check_rights.py`, `rights/signoff.json`, `/LICENSE`, `tests/test_rights.py` |
| [Tamper-evident audit log (SEC-007)](audit/README.md): event_log and sod_audit hash-chained at commit, a read-only auditor role, a verifier that names the first broken link, and a daily main-only export that publishes only the head hash | `audit/` (verify_chain.py, export_log.py), `/blueprint/core/migrations/0046_tamper_evident_log.sql`, `/.github/workflows/audit-anchor.yml`, `/blueprint/core/tests/test_tamper_evident_log.py` |
| [Agent identity (SEC-001)](agent-identity.md): agents act as the signed-in person | `identity/truth_table.csv` |

Checks: `python security/check_policy.py`, `python security/rights/check_rights.py`, `python security/sensitivity/check_register.py`, `python security/pii/detect.py check FILE` (and `python -m pytest security`). CI runs it on every push.
