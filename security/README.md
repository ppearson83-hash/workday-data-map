# Security policy (published)

| Document | Data |
|---|---|
| [Autonomy policy (SEC-002)](autonomy-policy.md): what an agent may do with each command | `autonomy/` (policy.json, commands.csv, rules.csv, workday_write_ops.csv) |
| [Sensitivity register (SEC-004)](sensitivity/README.md): one class for every target column, Workday domains mapped to classes | `sensitivity/` (register.csv, domain_classes.csv) |
| [Agent identity (SEC-001)](agent-identity.md): agents act as the signed-in person | `identity/truth_table.csv` |

Checks: `python security/check_policy.py`, `python security/sensitivity/check_register.py` (and `python -m pytest security`). CI runs it on every push.
