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

Models: generic commercial (baseline), insurance, banking and capital markets, healthcare providers, higher education, public sector, not-for-profit, professional services, software and SaaS, manufacturing and distribution, retail and consumer, energy and utilities, real estate.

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

### Checks every solution must pass (`tests/test_industry_solutions.py`)

The folder name matches `industry` and `sub_sector`; the solution holds together; it is buildable; every table,
business process and domain is real; it scores as its own industry (and sub-sector) with nothing missing from its
model or the generic baseline; it builds every recipe card of its model; it holds no tenant names. The e2e suite opens
every published solution and checks it says Buildable.

Company names, addresses, people and IDs in a solution are invented. Everything is in our own words.
