# Workflows that hold tenant credentials (SEC-032, SEC-034)

The repository is public and main is not protected. A `push` workflow runs the pushed branch's copy of the workflow
and its code, so a branch could change a write guard (or the list of demo tenants it allows) and still get the
credentials. This page sets out how the credentials are kept away from branch code.

## Every workflow that holds them

| Workflow | Trigger | Code it runs | Credentials |
|---|---|---|---|
| `tenant-build-request.yml` → `tenant-build.yml` | push of `tenantbuild/requests/*.json` on a branch | stage 1: the branch's, no secrets; stage 2: main's (`workflow_run`, `ref: main`) | Workday, in stage 2 |
| `capture-request.yml` → `capture.yml` | push of `capture/requests/*.json` on a branch | the same two stages | Workday (read), in stage 2 |
| `assessment-pull-request.yml` → `assessment-pull.yml` | push of `assessment/pull_requests/*.json` on a branch | the same two stages | Workday (read, through the pull gate), in stage 2 |
| `migrate.yml` (job `request`) → `migrate-run.yml` | push of `migrate/requests/*.json` on a branch | the same two stages | Workday and Business Central, in stage 2 |
| `migrate-sync.yml` | run by hand | main's | Workday and Business Central |
| `tenant-daily.yml` | schedule, or by hand | main's | Workday (read) |

Every job that names `MIGRATE_SETTINGS`, `WORKDAY_MIGRATE_CLIENT_SECRET`, `WORKDAY_REFRESH_TOKEN` or
`BC_CLIENT_SECRET` runs in the environment `tenant-write`. GitHub runs a `workflow_run` workflow from main's copy of
the file, and stage 2 checks out `ref: main`, so the runner code, the write guards and the demo tenant list all come
from main. Only the request JSON comes from the branch, as data. Stage 1 finds the request, uploads only the request
JSON and its name, and holds no secret. Stage 2 checks that handover with `.github/scripts/handoff.py <kind>`, which
accepts:

- exactly two plain files;
- a name matching the request pattern;
- one JSON object, under 64 KB (256 KB for capture), with the fields its runner expects (Tenant Build: a known
  command and a fingerprint; capture: named items; migrate: a command and an args object; assessment pull, 4 KB:
  only the name of a run file template that main holds, and an optional reason);
- a request name not already on main (it has run).

Main's runner then applies every rule. `security/tests/test_write_workflows.py` fails if:

- a stage 1 workflow gains a secret or an environment;
- a stage 2 workflow gains a push, dispatch, schedule or call trigger, or checks out the event's head;
- any job holds one of those secrets outside `tenant-write`, or in a workflow a push or pull request starts;
- another workflow starts holding them.
- the assessment pull pair drifts from its reviewed shape: stage 1 must equal `capture-request.yml` but for its name and
  request folder, and stage 2 must give the credentials to the one step that runs `assessment/connector/demo_pull.py`,
  run nothing else, and upload only the sealed file for 7 days.

The assessment pull (ASM-023) reads the demo tenant through `security/pull_gate` and nothing else. The request cannot
name packs, a tenant or a query: those come from main's template (`assessment/connector/demo/`). The tenant host and
name are filled in from the secrets inside the one step and never written to `$GITHUB_ENV`, a repository file or the
job log. Its result is fetched with `assessment/connector/fetch_pull.sh <assessment-pull run id>`.

A capture or migrate result now belongs to the stage 2 run: `capture/fetch_artifact.sh` and
`migrate/tools/fetch_run.sh` take the `capture` or `migrate-run` run id. Those runs are listed under main (a
`workflow_run` runs on the default branch); find yours with
`gh api "repos/OWNER/REPO/actions/workflows/migrate-run.yml/runs?per_page=5" --jq '.workflow_runs[]|[.id,.created_at,.conclusion]'`.
Only the newest pending run of a queue is kept: migrate requests share one queue across branches (no two loads
write at once), so push one request and the next once it has started.

## What it holds only with

Main is not protected today, and anyone who can push a branch can also push to main. They could change `ops.json`,
`demo_tenants` or the guard there, or add a workflow on main that uses `environment: tenant-write`. So this moves
the boundary from "any branch" to "main". It means "reviewed code" only once main needs a reviewed pull request (a
ruleset), or `tenant-write` has required reviewers. Until then the lint test catches mistakes, not a determined
pusher.

## Owner step: move the credentials into the environment

Until this step is done, the credentials are repository secrets, and any branch workflow could read them directly.
In **Settings, Environments, tenant-write** (GitHub creates it on the first stage 2 run, or create it by hand):

1. Under **Deployment branches and tags**, choose **Selected branches and tags** and add `main` (ref type Branch).
2. Add the secrets `MIGRATE_SETTINGS`, `WORKDAY_MIGRATE_CLIENT_SECRET`, `WORKDAY_REFRESH_TOKEN` and
   `BC_CLIENT_SECRET` there.
3. Delete the four repository-level copies (Settings, Secrets and variables, Actions). All six workflows above
   read them through the environment, so nothing else needs them.
4. Optionally, add a required reviewer, or protect main with a ruleset that needs a reviewed pull request (see
   above).

## Other secrets (SEC-040)

Any job in a workflow that a push or a pull request starts, and that names a secret, must run only on main (its `if:`
names `refs/heads/main`) and in a GitHub environment that the owner limits to main. `security/tests/test_secret_scope.py`
fails otherwise. The model key (ANTHROPIC_API_KEY) lives in the `model-evals` environment: `evals.yml` runs the model
only in `model-run` (by hand, from main) and `live-behaviour-model` (after a merge to main); pull requests get the
scripted packs. Owner step: create `model-evals` limited to main, move ANTHROPIC_API_KEY into it, and delete the
repository-level copy, which any branch push workflow can read.

The INT-020 reference run (`integration-run.yml`) reads `INT_REF_SFTP_KEY` from the `integration-runs` environment.
Owner step: in Settings, Environments, integration-runs (GitHub creates it on the first run), limit deployment
branches to `main`, then run `bash engine/host/new_key.sh`. The job's `if:` on main is a tripwire only: a branch can
edit it and dispatch itself, so the environment's branch rule is what keeps the key on main.

## Starting stage 1 by hand

A push from a cloud session sometimes starts no workflow (seen 2026-12-02). For the tenant-build, capture and
assessment-pull pairs, stage 1 can also be dispatched by hand on the branch (`workflow_dispatch`, input `request`):

```
gh api -X POST repos/<owner>/<repo>/actions/workflows/tenant-build-request.yml/dispatches -f ref=<branch> -f 'inputs[request]=tenantbuild/requests/0001-name.json'
```

The input reaches `.github/scripts/pick_request.py` only as an env var. It must be exactly one `<folder>/NNNN-name.json`
path that the branch adds relative to main; a dispatch on main hands over nothing. Stage 2 accepts a `push` or
`workflow_dispatch` stage 1 and nothing else, still runs main's code, and still checks the request with `handoff.py`.
Stage 1 names its artifact with its run attempt, and stage 2 downloads that attempt's, so a rerun hands over its own file.

## What a watcher learns from size and time (SEC-045)

Every tenant result leaves the run sealed by `timeline/seal.sh` (assessment pull, capture, migrate, tenant build,
tenant daily). Before encryption the tar is padded with zero bytes to the next size band (64 KiB, 256 KiB, 1 MiB,
4 MiB, 16 MiB, 64 MiB, 256 MiB, 1 GiB, then whole GiB), and the log line names the band, not the byte count. The
artifact size, the upload log and the base64 copy that migrate and tenant builds up to the 4 MiB band print all
show the band only. Unsealing needs no change: tar stops at its end-of-archive marker (`timeline/tl.py unseal`,
`assessment/connector/fetch_pull.sh`, `migrate/tools/fetch_run.sh`, `tenantbuild/fetch_run.sh`,
`capture/fetch_artifact.sh`). Test: `tests/test_timeline.py` (`test_sealed_size_shows_only_a_band`). Padding can
make a result up to four times larger, and `openssl cms` holds it in memory: fine for today's results (well under
the 1 GiB band), worth revisiting if a run ever nears the runner's memory.

Not covered: the migrate run prints a scrubbed copy of its result in clear (`migrate/cli.mjs` `publicCopy`), and
that copy keeps whole-number counts, such as rows loaded per entity, by the earlier public-logs decision (#161).
For migrate the counts in the log are therefore exact, and padding its sealed file adds nothing. Follow-up: band
or drop those counts once the migration thread agrees (operators can read exact counts from the sealed result with
`migrate/tools/fetch_run.sh`).

Run time is the remaining signal: a job that reads more takes longer. Decision (2026-12-03): accept it. Time is
dominated by the tenant's response times and GitHub's runner start, so it is a weak and noisy proxy for counts, and
a fixed minimum run time would spend free Actions minutes on every run while still leaking whatever exceeds it.
Revisit if a run ever pulls per-person records whose count is itself sensitive. The migrate counts above are a
much stronger signal than run time and are tracked separately.
