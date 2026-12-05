# Industry models (IND-001, IND-002)

Which Financial Data Model (FDM) fits which industry, and which one a tenant is already shaped for.

- `build.py` holds the frameworks and writes `frameworks.json` (public, served to the **Build · Industry models** page, `#industry`). Run `python3 industry/build.py` after editing; tests run `--check`.
- `score.py` rates an FDM profile against every framework: `python3 industry/score.py <profile.json> --out <private dir>`.
- `sample_profile.json` is a made-up insurer profile used by the tests. It is not tenant data.

## What a framework holds

Every industry answers the same eight decisions:

| # | Decision | Question |
|---|---|---|
| 01 | Posting grain | What detail reaches the ledger? |
| 02 | Accounting route | Source system, rules engine on imported events, or native Workday? |
| 03 | Books and basis | Which sets of balances must exist side by side? |
| 04 | Dimensions | Which worktags are governed and required? |
| 05 | Measurement feeds | Who produces and signs off estimates and true-ups? |
| 06 | Cash and settlement | Who instructs, pays, collects and reconciles? |
| 07 | Control and lineage | How do we prove and replay a balance? |
| 08 | Close, security and FX | Who owns each entity and book, who sees what, how currencies translate? |

Then: signature accounts, a worktag spine, books and ledgers, other signals (journal sources, categories, posting rules, sales items), a recipe card starter library and six accelerators (four to configure and build, two to operate and assure). Sub-sectors add their own accounts, worktags and recipes; insurance has P&C carrier, life insurer, health insurer, broker and MGA, and reinsurer.

Models: generic commercial (baseline), insurance, banking and capital markets, healthcare providers, higher education, public sector, not-for-profit, professional services, software and SaaS, manufacturing and distribution, retail and consumer, energy and utilities, real estate, life sciences and pharma.

The content is our own wording of common industry accounting practice. It names Workday features (worktag types, book codes, Accounting Center) only to say where a design lands.

## Profiles and scores are private

A profile summarises one tenant's FDM: ledger account names, worktag value counts by type, custom worktags and organizations, books, book codes, ledger types, customer-created journal sources, posting rules, spend and revenue categories and sales items. That is tenant data (SEC-003). Keep profiles and their scores in the private store (`/mnt/project-files/tenant-captures/fdm-industry/`), never in the repo or on the site.

How the fit is worked out: 40% signature accounts, 30% worktags, 20% books and ledgers, 10% other signals. A worktag counts only when its type has values in the tenant, or an active custom worktag or custom organization has a matching name. Journal source signals look only at sources the customer created, because delivered sources exist in every tenant. The verdict names an industry only when its fit reaches 50; below that the tenant is generic. Books score high for most models in tenants that carry Workday's sample multi-book setup, so read the accounts and worktags columns first.

## Adding an industry or sub-sector

Add it to `INDUSTRIES` in `build.py` with all eight decision answers, six accelerators, and a decision id on every item; give each item regexes that would not match an unrelated chart (test against `sample_profile.json` and a generic chart). Then rebuild and run `python -m pytest tests/test_industry.py`.

## Full Workday solutions (IND-003)

An industry model says what a Financial Data Model for that industry needs. A solution is the build itself: a complete
Workday setup for one invented company in that industry, kept as load files in `solutions/<key>/`, where `<key>` is the
industry id (`saas`) or `<industry>-<sub-sector>` for a sub-sector (`insurance-pc`). Software and SaaS is the golden
template; copy its folder to start another.

- `solution.json` holds `industry` (and `sub_sector` for a sub-sector solution), `name`, `summary`, `scenario`,
  `components` in build order, `recipes` (how each of the model's recipe cards runs in the build) and `prerequisites`
  (catalog tables the solution relies on but does not build, each with a sentence saying whether Workday delivers it or
  the tenant creates it first).
- Each component has: `id`, `title`, `what`, `file` (and `also` for extra files), `method` (`api`, `eib`, `guided`,
  `delivered` or `integration`), `operation` (the write web service, one or a list; required for `api` and `eib`),
  `tb` (the Tenant Build step, if one exists), `kind` (`setup`, or `proof` for invented customers, contracts and projects
  that let the proof reports show something), `tables`, `bps`, `domains`, `decisions` (D1-D8) and `fields`.
- `fields` maps every column of every file the component loads: `{"file.csv": {"Column": "table.column" | null |
  {"via": "<component id>", "why": "..."}}}`. A mapped field must be a real, writable (not `_der`) column of one of the
  component's tables in `data/columns.parquet`. Null marks a guidance column nothing loads. `via` says which step
  loads a value the catalog has no field for here (a revenue category's account goes in through the posting rules).
  A column listed in `refs` points at other objects, so it may not be null.
- `operation_why` explains an operation Atlas maps to other tables (Add_Update_Organization loads any organization type).
- `keys` lists the ID columns that must be unique; `refs` lists every cross-file reference
  (`{"file", "column", "to": [[file, ID column]], "what", "many"}`), each checked for known values and build order;
  `account_text` lists free-text columns whose four-digit numbers must be accounts in the chart; `templates` adds
  Tenant Build template files beyond the standard ones. All of these live in the solution, so a new industry with new
  files never edits shared code.
- `books.csv` rows with Basis `Primary` are books, `Ledger` rows are ledger types beside Actuals (commitment, obligation), and
  any other basis is a book code.
- `worktag_types.csv` lists the worktags (`Worktag, Workday object, Type ID, Delivered or custom, Value owner, Values
  file, Required on`); `score.py` counts each worktag's values from its values file, so the solution scores like a tenant.

`python3 industry/solutions.py` checks each solution, runs the buildability check, and writes one
`published/<key>.json` per solution for the page (`#industry/<industry>[/<sub-sector>]/solution`). One file per
solution, so threads building different industries never touch the same generated file. `--check` fails if any is stale.

### Buildability check (IND-004)

`validate.py` proves each component can be built in Workday, in the order listed, through a real route. The build
fails on any gap; the page shows the counts, the prerequisites and the notes.

- Tables: every table is in the Atlas catalog (or Tenant Build's setup tables).
- Fields: every file column is mapped to a real catalog field, or marked null as guidance.
- Relationships: every mapped field that points at another object (its `ref_tables`) points at something an earlier
  (or the same) component builds, or a listed prerequisite. A component builds a table only when it maps a field into
  it or its write operation covers it; listing the table is not enough, and integration or delivered steps build
  nothing (delivered tables must be prerequisites). Every cross-file reference `solutions.py` follows (a
  company's fiscal schedule, a sales item's revenue category) must point backwards in the build order.
- Load route: `api` and `eib` components name a write operation that exists in `data/apis.parquet` and is not
  read-only; `guided` components name the security domain a person needs, and get a note when a write service exists;
  a `tb` step must exist in `tenantbuild/packages/catalogue.json` with the same operation.
- Security and processes: every domain a component names exists and is granted to a group in `domain_policies.csv`,
  and at least one of a buildable step's domains is granted with modify or put access (an implementation group holds
  the set-up domains during the build; a named group keeps each one after go-live); `domain_policies.csv`,
  `business_processes.csv` and a security step are required; every business process a proof component runs
  is configured in `business_processes.csv`; security and business processes come before any proof data.
- Dry run: files Tenant Build loads with its own templates (locations, organisations, jobs, security groups, domain
  policies, workers) go through its template reader row by row with no rejected row.

### What every solution covers (IND-005)

`checklist.json` lists the areas every solution must cover: seven finance areas (entities and calendar, chart of
accounts and books, worktags, revenue, spend, posting rules, projects) and eighteen HR areas. Each component names the
areas it covers in `covers`; an area a solution leaves out goes under `not_applicable` with the reason. The check fails
on an area nobody covers. The page shows which component builds each area.

| HR area | What to build | Industry examples |
|---|---|---|
| HR-ORG organisation and headcount | supervisory organisations, staffing model, matrix organisations | hospital wards and service lines; plant and shift teams |
| HR-JOB job catalogue | families and groups, profiles, management levels, job levels, categories, classifications, exempt status | pharma: GxP-regulated job flag on profiles; banking: certified and senior manager functions |
| HR-WT worker types | employee and contingent worker types and their rules | agency nurses; seasonal retail staff; contract engineers |
| HR-POS positions | positions where headcount is budgeted | public sector establishment; hospitals' funded posts |
| HR-TIME schedules | work schedule calendars, shifts and rotas, holiday calendars | 24/7 shift patterns in utilities, healthcare and manufacturing |
| HR-ABS time off and leave | plans, accruals, carryover, leave types by country | statutory leave in each country; academic sabbaticals |
| HR-COMP compensation | grades and ranges, salary/hourly, bonus, commission, allowance, merit, stock, packages, eligibility | insurance: sales commission; banking: deferred bonus and clawback; healthcare: shift and on-call allowances |
| HR-BEN benefits | benefit groups and plans, or the broker and the data they need | public sector defined-benefit pensions |
| HR-PAY payroll | pay groups and period schedules; Workday payroll or the provider interface | weekly hourly payroll in retail and manufacturing |
| HR-REG regulated roles | certifications, licences and registrations a job needs, mandatory training, background and right-to-work checks, what happens when one lapses | pharma: GCP and GMP training, qualified person, inspection-ready training records; insurance: licensing and CPD, fit and proper; healthcare: professional registration and credentialing; construction and energy: safety certificates; financial services: regulatory references |
| HR-ONB joiners and leavers | onboarding plans, probation and notice, hire and termination reasons, offboarding | clinical staff cannot start until credentialing completes |
| HR-TAL performance and talent | review templates, goals, calibration, succession | conduct ratings for regulated staff in financial services |
| HR-SKL skills and learning | skills, competencies, the learning that keeps people qualified | GxP curricula; continuing education credits |
| HR-ER employee relations | unions, collective agreements, works councils, grievance and discipline | manufacturing, utilities, public sector and healthcare unions |
| HR-BP HR processes | hire, onboarding, job and pay change, time off, leave, review, contingent worker, termination, offboarding, with approvals | |
| HR-SEC HR security | HR, compensation, absence and manager roles and their domains | |
| HR-RPT HR reports | headcount and attrition, pay in range, compliance due or lapsed, time off, onboarding | |
| HR-PROOF proof workers | invented positions and workers hired through the template | |

### Checks every solution must pass (`tests/test_industry_solutions.py`)

The folder name matches `industry` and `sub_sector`; the solution holds together; it is buildable and covers the checklist; every table,
business process and domain is real; it scores as its own industry (and sub-sector) with nothing missing from its
model or the generic baseline; it builds every recipe card of its model; it holds no tenant names. The e2e suite opens
every published solution and checks it says Buildable.

Company names, addresses, people and IDs in a solution are invented. Everything is in our own words.
