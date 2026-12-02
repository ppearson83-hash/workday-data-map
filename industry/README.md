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
