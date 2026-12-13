# CI is the gate to the public site (SEC-018)

Production is the Cloudflare Worker deployed by `.github/workflows/deploy-cloudflare.yml`. That workflow is the
only path to production, and it deploys only after the full CI for the same commit has passed.

## How the gate works

On every push to `main` (and on a manual run; on any other branch the checks run but `deploy` is skipped), `deploy-cloudflare.yml`:

1. Runs the CI as reusable workflows on the commit being deployed:
   - `pipeline.yml`: supply-chain check (below), pytest, KB validator, rebuild and drift check, the publish
     allow-list and tenant-data scan (SEC-003), `npm test`.
   - `engine.yml`, `blueprint-schemas.yml`: always run here, even though pull requests only run them when their
     paths change.
   - `e2e.yml`: Playwright smoke tests against a local copy of the commit.
2. `deploy` has `needs:` on all four and no `always()`, so one failed or cancelled job skips the deploy and
   production keeps the last good version.
3. After a deploy, `smoke` runs Playwright against the deployed URL.
4. `not-deployed` (MAP-010) runs on `main` whenever `deploy` did not succeed, names each gate job that failed, was
   cancelled or timed out, and fails, so the run and the commit go red instead of quietly grey. A run that was
   still queued when a newer push replaced it has no jobs and stays cancelled; the newer run deploys.

The pipeline, engine and blueprint workflows no longer have their own `push: main` trigger: on `main` they run
only inside the gate, so a commit is checked once and the result is the one the deploy depends on.

The deploy token is the secret `CLOUDFLARE_API_TOKEN` in the GitHub environment `cloudflare`, whose deployment
branches are `main` only. Pull request workflows never reference it, and every workflow keeps
`permissions: contents: read`.

## Supply chain

- Every remote `uses:` names a 40-character commit SHA with the version in a comment. The Postgres service image
  is pinned by digest.
- `requirements.lock` and `engine/requirements.lock` carry a `--hash` for every file PyPI publishes for each pin,
  and workflows install with `pip install --require-hashes`. A changed byte fails the install.
- npm installs use `npm ci` (integrity hashes from `package-lock.json`). Wrangler is locked separately in
  `.github/deploy/` so the root install stays small; nothing runs `npx --yes` or `npm install`.
- `.github/scripts/check_supply_chain.sh` (job `supply-chain` in `pipeline.yml`) fails on a tag or branch
  reference, a lock entry without hashes, a `pip install` without `--require-hashes`, or an npm install outside a
  lock file.

### Upgrading

- Python package: change the version in the lock file, run `python3 .github/scripts/hash_lock.py requirements.lock`
  (or `engine/requirements.lock`), then `pipeline/run.sh` and commit `data/manifest.json` (it hashes the lock file).
- Action: `git ls-remote https://github.com/actions/<name>.git refs/tags/vX.Y.Z` (use the `^{}` line for an
  annotated tag) and replace the SHA and the version comment.
- Wrangler: change `.github/deploy/package.json`, run `npm install --package-lock-only` in `.github/deploy/`,
  commit both.

## Branch protection

**2026-12-03: one required check, auto-merge.** Every pull request runs `.github/workflows/ci.yml`, whatever it
changes. Its job `plan` reads `.github/ci/suites.json` and starts only the suites (the workflows below, as reusable
workflows) whose paths changed; its job `checks` runs on every pull request (unique migration numbers; shared or
generated files must come with the latest main); its last job **`ci-gate`** passes only when `plan` and `checks`
passed and every suite passed or was skipped by `plan`. A ruleset on `main` requires `ci-gate` and the commit status
`fresh` (below), not strict
(a pull request does not have to catch up with main unless `checks` says so), so:

- After its fresh review (and Security's READY where Security reviews) a thread adds the label **`automerge`**:
  `gh api -X POST repos/ppearson83-hash/workday-data-map/issues/<n>/labels -f 'labels[]=automerge'`.
  The label bot (CI-003) then turns on GitHub auto-merge: `automerge-signal.yml` runs on the pull request with no
  secrets, and `automerge.yml`, a workflow_run that runs main's copy (GitHub blocks `pull_request_target` on public
  repositories by default), reads the pull request from the API and acts with the secret `AUTOMERGE_TOKEN`
  in the environment `automerge` (main only); it also re-checks on every push, because GitHub starts no pull_request run while a pull request has a merge conflict, or merges at once if the pull request is already green, and GitHub merges the moment
  `ci-gate` and `fresh` are green. Removing the label turns auto-merge off. Never before the review: green alone
  is not a review. Auto-merge stays on when more commits are pushed (merging main in, say), so a thread that pushes
  new code after its review removes the label first and adds it again after the next review. The secret is a fine-grained token Phill creates (Contents, Pull requests and Workflows read and
  write, this repository); the built-in `GITHUB_TOKEN` cannot be used, because its merges start no workflows on main.
- A pull request that changes `data/`, migrations, a `schema.sql`, a `migration_map.csv`, a lock file, the
  pipeline or other generated outputs (`fresh_paths` in `suites.json`) must contain every change main has made
  to those paths since the branch point (main's docs, backlog or code-only commits don't count), so it is built and tested on what it lands on. `checks` posts the answer as the commit status `fresh`, and
  `main-moved.yml` sets `fresh` to failure on every such open pull request whenever main gains a change to those paths that it lacks, so a pull
  request that was green before another one merged cannot auto-merge stale.
  **The refresh bot (`refresh.yml`, CI-004) sends labelled data pull requests to main one at a time, oldest
  first.** After every `main-moved`, `ci` or `automerge` run it waits while one labelled data pull request is
  fresh (being checked or merging); otherwise it merges main into the oldest stale one in a job with no secrets
  (main's `refresh_merge.sh` against the pull request's checkout), merges the shared registers
  (`architecture/modules.json`, `security/sensitivity/register.csv`) row by row with `merge_registers.py` (CI-006),
  takes main's copy of conflicting generated files (`generated` in `suites.json`), reruns the pipeline and kb
  checks, and pushes the result with `AUTOMERGE_TOKEN` from a job that runs only main's code, after checking it
  differs from a plain merge of the two only in generated files and in registers that are exactly main's
  row-by-row merge. CI then runs and auto-merge lands it. A conflict in any other file, a failed rebuild, a rejected result or
  a red `ci-gate` takes the pull request out of the queue (label and auto-merge off) with a comment.
  Until `AUTOMERGE_TOKEN` is set the bot cannot push, so data pull requests keep the backlog thread's one-at-a-time
  order and its go. Code-only and docs pull requests never need a go. Behind main: merge main in (for
  `data/`, take main's generated files and rerun `pipeline/run.sh`; for a register conflict run
  `python3 .github/scripts/merge_registers.py`, which merges them row by row and leaves a real clash to you), push,
  and the gate reruns.
- If GitHub drops a pull request's events, `ci-gate` never appears and the pull request cannot merge, unlike a
  workflow that was skipped by a path filter. Run `ci` by hand on the branch (workflow_dispatch, full run) to put
  a gate on the commit.
- On `main` nothing is filtered: the deploy gate runs pipeline, engine, blueprint-schemas and e2e, and act,
  psa-act, evals, fabric, leave and backlog-light run on every push (migrate keeps its path filter, because its
  push trigger also hands request files over on branches).
- Adding a suite: give the workflow `on: workflow_call`, add its paths to `suites.json` and a job and output to
  `ci.yml` (the gate fails a suite that `plan` did not name).

The history below is kept for the record.

### Before 2026-12-02: not available on the private plan

The repository is private on GitHub Free. The branch protection and rulesets APIs answer "Upgrade to GitHub Pro
or make this repository public to enable this feature" (checked 2026-12-01). So required status checks and
enforced code-owner review cannot be switched on, and anyone with write access can still push to `main`.

What still holds without it: a push to `main` that fails CI does not reach production, because the deploy waits
for CI in the same run. `.github/CODEOWNERS` requests the owner's review on the paths that decide what is served.
If the repo moves to GitHub Pro (or Team), turn on for `main`: require a pull request, require code-owner review,
require the checks `pipeline / supply-chain`, `pipeline / rebuild-and-test` and `e2e / smoke`, and block force
pushes. Record the date here.

## Speed and the Actions budget (AI-031)

On 2 December 2026 the repository ran about 1,300 workflow runs in two days, used up the included Actions
minutes, and every check and deploy stopped for about six hours. The repository is now public, so standard
GitHub-hosted runners cost nothing. The rules below are kept for speed: fewer queued runs means checks finish
sooner and merges wait less.

### Which workflow runs when

| Workflow | Runs on | Why |
|---|---|---|
| `ci.yml` | every pull request | Plans the suites below by path (`.github/ci/suites.json`), runs the cheap checks, and reports `ci-gate`, the one required check |
| `pipeline.yml` | pull requests (through `ci.yml`), except changes only to `backlog/` (other than `backlog/health/` and `backlog/tools/`), `BACKLOG.md`, `backlog.json` or `docs/`; and inside the deploy gate | Supply chain, secret scan, rebuild and drift checks cover almost every folder, so it filters out only what nothing reads |
| `e2e.yml` | same filter as `pipeline.yml`; inside the deploy gate; daily against production | The site can change from any folder that feeds `data/` or the Worker |
| `engine.yml` | pull requests touching `engine/`, `data/`, `mcp/data/`; inside the deploy gate | Engine outputs depend only on these |
| `blueprint-schemas.yml` | pull requests touching `blueprint/`; inside the deploy gate | Schemas depend only on `blueprint/` |
| `evals.yml` | pushes and pull requests touching `mcp/`, `kb/`, `data/`, `evals/`, `blueprint/core`, `blueprint/psa`, `blueprint/demo`, `security/autonomy`, `security/sensitivity` | Scores the MCP server; its `release-gate` job scores the act tools and text-to-SQL and fails below the minimum or on a failing scope-leak case (AI-008, `evals/README.md`) |
| `migrate.yml` | pushes and pull requests touching `migrate/` | Migration code only. Holds no secret: a new request file is handed to `migrate-run.yml` (SEC-034) |
| `assessment-pull-request.yml` → `assessment-pull.yml` | a push that adds `assessment/pull_requests/NNNN-*.json` on a branch | One gated, read-only assessment pull from the demo tenant (ASM-023). Stage 1 holds no secret; stage 2 runs main's code in `tenant-write` (SEC-034) |
| `backlog-light.yml` | pull requests and pushes to `main` touching `backlog/`, `BACKLOG.md`, `backlog.json`, `docs/` | The one light job for those changes: JSON parses, `build_backlog.py` output is current (rebuilt with the committed date via `BACKLOG_DATE`), backlog tool tests pass, and the same gitleaks secret scan as `pipeline.yml` |
| `deploy-cloudflare.yml` | pushes to `main` with the same filter as `pipeline.yml` | A backlog-only or docs-only push serves nothing new, so it skips the gate and the deploy. Any other push runs every gate workflow, so the deploy still needs every check that covers the change |
| `exit-drill.yml` | pull requests touching `security/exit/`, the leak suite, the chain verifier or a core migration (through `ci.yml`); weekly (Tuesday, Worker cron) and on demand | Exports a seeded core, restores it on the runner's stock PostgreSQL and checks counts, checksums, the chain head and the leak suite on the restored copy (SEC-015, `docs/EXIT_RUNBOOK.md`). Holds no secret |
| `actions-usage.yml` | weekly (Monday) and on demand | Reports this month's runs and run time against the budget below |
| `kb-drift.yml` | weekly (Wednesday, Worker cron) and on demand, on `main` only | Checks the PSA knowledge base against Workday's public operation directory (AI-015, `python -m kb.drift`); opens a pull request from a `bot/kb-drift-*` branch only when something drifted |

A change to `backlog/health/` or `backlog/tools/` still runs the full pipeline, because `backlog/health/checks.json`
feeds `data/health_checks.parquet` and pytest runs the backlog tool tests.

### Parallel database shards (CI-007)

The database tests in `blueprint-schemas.yml` run in parallel shards, each on its own Postgres: `core (1/4)` to
`core (4/4)`, and `upgrade (1/4)` to `upgrade (4/4)` when the core build changed (CI-005). `finance` runs beside
`check`. `.github/scripts/test_shards.py` splits the test files by the seconds in `.github/ci/test_weights.json`,
heaviest first onto the lightest shard, and each shard runs `--check` first, which fails unless every test file is
in exactly one shard. A new test file is picked up by itself (it weighs 15 seconds until measured). The slowest
single file (`test_access.py`, the leak suite) sets the floor: about 4 minutes. Same tests, same gates, run side by
side instead of one after another.

### Check before you push (CI-007)

`tools/precheck.sh` plans the suites like `ci.yml` (committed changes against `origin/main`) and runs the ones that
run locally: the cheap checks, the pipeline rebuild, drift check and pytest, and with `PGHOST` set the
`blueprint-schemas` schema load, collision checks and the database test files the branch changed (`--db-all`: every
core test, about 12 minutes). Anything it cannot run (no Postgres, Node, `node_modules`, or a suite with its own
toolchain) is listed as not run, never as passed. `--quick` runs only the static checks. The pipeline job runs
pytest once, after the drift check proves the rebuild left every file in the checkout as committed.

### Narrow e2e (CI-007)

`e2e` runs on a pull request only when something it serves can change: the files `pipeline/publish.json` publishes
and every module `e2e/serve.mjs`, `mcp/node.js` and `worker/index.js` import. `tests/test_ci_suites.py` follows
those imports and fails if a reached file falls outside the filter, so a new import cannot silently escape it. Main
still runs every suite before each deploy (`deploy-cloudflare.yml`), which is the backstop for anything the filters
let through.

### Superseded runs

Every pull request workflow has a concurrency group per pull request with `cancel-in-progress`, so a new push
cancels the older run on the same pull request. Runs called by the deploy gate get a group unique to their run, so
they never cancel each other. `deploy-cloudflare.yml` keeps `cancel-in-progress: false`: a running deploy always
finishes, and only the newest waiting push deploys after it.

### Budget

**2,000 wall-clock minutes a month**, the allowance GitHub Free gives a private repository. It costs nothing
while the repository is public, but it is the line to stay under if the repository goes private again (FIN-025
trigger T5). `actions-usage.yml` reports against it weekly and warns when it is passed. Run it now from the Actions
tab, or locally: `GITHUB_TOKEN=$(gh auth token) GITHUB_REPOSITORY=ppearson83-hash/workday-data-map python3 .github/scripts/actions_usage.py`.
