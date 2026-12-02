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

## Branch protection: not available on this plan

The repository is private on GitHub Free. The branch protection and rulesets APIs answer "Upgrade to GitHub Pro
or make this repository public to enable this feature" (checked 2026-12-01). So required status checks and
enforced code-owner review cannot be switched on, and anyone with write access can still push to `main`.

What still holds without it: a push to `main` that fails CI does not reach production, because the deploy waits
for CI in the same run. `.github/CODEOWNERS` requests the owner's review on the paths that decide what is served.
If the repo moves to GitHub Pro (or Team), turn on for `main`: require a pull request, require code-owner review,
require the checks `pipeline / supply-chain`, `pipeline / rebuild-and-test` and `e2e / smoke`, and block force
pushes. Record the date here.
