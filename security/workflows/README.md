# Workflows that hold tenant credentials (SEC-032)

The repository is public and main is not protected. A `push` workflow runs the pushed branch's copy of the workflow
and its code, so a branch could change a write guard (or the list of demo tenants it allows) and still get the
credentials. This page sets out how the credentials are kept away from branch code.

## Tenant Build: done

| Stage | Workflow | Code it runs | Secrets |
|---|---|---|---|
| 1 | `tenant-build-request.yml` (push, not main) | the branch's | none |
| 2 | `tenant-build.yml` (`workflow_run` after stage 1) | main's: GitHub runs the default branch's copy of a `workflow_run` workflow, and it checks out `ref: main` | the migration credentials, through the `tenant-write` environment |

Stage 1 finds the request file, runs the offline tests and uploads only the request JSON and its name. Stage 2
checks that handover with `.github/scripts/tb_request.py`, which accepts:

- exactly two plain files;
- a name matching the request pattern;
- one JSON object under 64 KB, with a known command and a fingerprint;
- a request name not already on main.

Main's tenantbuild client then applies every write rule. `security/tests/test_write_workflows.py` fails if:

- stage 1 gains a secret;
- stage 2 gains a push or dispatch trigger, or checks out the event's head;
- another workflow runs Tenant Build with the credentials.

## What it holds only with

Main is not protected today, and anyone who can push a branch can also push to main. They could change `ops.json`,
`demo_tenants` or the guard there, or add a workflow on main that uses `environment: tenant-write`. So SEC-032 moves
the boundary from "any branch" to "main". It means "reviewed code" only once main needs a reviewed pull request (a
ruleset), or `tenant-write` has required reviewers. Until then the lint test catches mistakes, not a determined
pusher.

## Owner step: move the credentials into the environment

Until this step is done, the credentials are repository secrets, and any branch workflow could read them directly.
In **Settings, Environments, tenant-write** (GitHub creates it on the first stage 2 run):

1. Under **Deployment branches and tags**, choose **Selected branches and tags** and add `main`.
2. Add the secrets `MIGRATE_SETTINGS`, `WORKDAY_MIGRATE_CLIENT_SECRET` and `WORKDAY_REFRESH_TOKEN` there.

3. Optionally, add a required reviewer, or protect main with a ruleset that needs a reviewed pull request (see
   above).

Delete the repository-level copies only once `capture`, `migrate`, `migrate-sync` and `tenant-daily` read them
through an environment too. Those four workflows still use the repository secrets, as does `BC_CLIENT_SECRET` (the
Business Central write credential in migrate and migrate-sync). `capture` and `migrate` run branch code with
credentials. `migrate-sync` and `tenant-daily` stop branch runs only with a `github.ref == main` check inside the
file, which a branch can delete. All four need the same treatment (follow-up rows). Until then, any branch workflow
can read the repository secrets directly.
