# Operating model (OPM-001)

A layer on top of the process map. It answers "which teams run this, where do they overlap, and what is the operating
model around them" for HR, Finance and PSA. Shown on the site as **Build, Operating model** (`#opmodel`). The
Architecture tab is unchanged; this is a separate view of the business, not of the software.

## What it holds

| Part | How it is made |
|---|---|
| **Teams** | `teams.json` groups the delivered Workday security groups by role into 24 teams (AP, AR and collections, accounting and close, controllership, compensation and benefits, talent acquisition, HR business partners, HR operations, payroll, project delivery and so on). Roles only, never people or tenant group names. |
| **Service tiers** | Six tiers: self service, managers and project leaders, business partners, centres of excellence, shared services, systems and security. Each team sits in one, and each tier says how an agent fits. |
| **Team by process area grid** | Every process-to-group link in the map (`data/processes.parquet`, `data/sod_matrix.parquet`, `data/process_steps.parquet`) becomes a team-to-process link: starts, approves, consulted (review and to-do steps) or informed (notification steps). Process areas come from the catalogue's subarea, or from the process name (`areas.name_rules`), marked inferred. |
| **Overlaps** | Team pairs that act on the same processes, and how many of those are hand-offs (one starts, the other approves). |
| **RACI per process area** | Responsible: teams with at least 20% of the area's starts. Accountable: the same for approvals. Consulted: review and to-do steps plus smaller approvers. Informed: notifications. |
| **Segregation of duties** | The blueprint's toxic pairs (core migration 0021, `security/sod`) mapped to the teams whose groups carry each duty, and every process one group can both start and approve (SEC-009 matrix), money events first. |
| **Agent slots** | For each team, the processes it starts split by the autonomy policy tier (`security/autonomy/commands.csv`): an agent drafts and a person submits, an agent completes under a rule, or people only. |

## How sure it is

Every link says whether it comes from Workday documentation (`docs`) or was inferred by a knowledge base
(`inferred`). None is checked against a tenant yet, and earlier work found that documented approval chains were often
wrong against the demo tenant. Treat the page as the starting design. The next step is a private overlay from the
tenant's own step history (WQL `businessProcessSteps`, see the approval mapping notes), kept off the public site.

## Changing it

1. Edit `teams.json` (a new group from the map must join a team, or `tests/test_opmodel.py` fails).
2. Run `python3 opmodel/build.py` and commit `operating_model.json`. Do the same after any change to data/: `tests/test_opmodel.py` fails while the file is stale. (It is not in `pipeline/run.sh`, so adding it did not change the pipeline hash in data/manifest.json.)
3. `python3 -m pytest tests/test_opmodel.py tests/test_architecture.py`.
