# Where generated integrations run (INT-020)

**Decision (2026-12-03): a generated integration runs as a scheduled GitHub Actions job in the customer's own
private repository, on the generic runtime (`python -m ie.host`). Customers without GitHub run the same command
from cron on a server of their own. Our public repository runs only the synthetic reference run below.** Paid spend
is 0: the project's no-paid-services rule holds, and both customer-owned options fit inside free allowances at the
volumes modelled.

The engine builds an integration as a mapping, a supplier spec and `build/integration.yaml`, which says it "runs on
the generic runtime outside Workday" without naming a host. The only compute the site has is a Cloudflare Worker on
the free plan (10 ms CPU and 50 outbound calls per request, docs/HOSTING.md), which cannot fetch a pay period's
extract and write a file in one request. This paper picks the host, and the reference run proves it.

## The options compared

Prices were read on 2026-12-01 and are the ones in `blueprint/finance/cost_model/inputs.json`. The cost per
integration is for one run each working day (22 a month) at about 2 billed minutes a run, which is 44 minutes a
month.

| | A. Customer's private GitHub repo (chosen) | B. Customer's own server, cron | C. A private repo per customer, hosted by us | D. Our Cloudflare Worker, cron trigger |
|---|---|---|---|---|
| Who owns it | Customer | Customer | Us | Us |
| Cost per integration a month | $0 inside GitHub Free's 2,000 included minutes (about 45 daily integrations); $0.26 at the $0.006 list price beyond that | $0 extra on a machine they already run | Same minutes as A, billed to us | Workers Free can't finish a run; Workers Paid is $5 a month and is a paid service |
| Scheduler | Workflow `schedule` (cron, UTC) plus a manual run | cron or a systemd timer | As A | Cron trigger |
| Secret store | Actions secrets in an environment limited to main; given to one step as a variable | Their vault or a root-only env file | Our Actions secrets, so we hold their supplier keys | Worker secrets |
| Where worker data rests | On the runner's disk during the job only (deleted when it ends), then at the supplier. Run log: counts and hashes | Their disk and their backups | On runners we pay for and logs we can read: we become a processor of their payroll data | Worker memory during the request |
| Run log and alert | Job summary and a 90-day artifact; a failed run fails the job, GitHub emails the owner, and the workflow opens one issue | Their log and their monitoring | As A, but the alert reaches us, not them | Workers logs (3 days) |
| Fit | Good: same code, review and audit trail as the rest of the blueprint | Good for customers who keep payroll files off cloud CI | Possible, but the data-protection cost outweighs the convenience | Not suitable |

Why A: the customer keeps the credentials, the data and the alert, the code is the same reviewed engine they
already have, and the cost is zero at the volumes a mid-sized customer has. B is the same command for anyone who
does not want GitHub to touch their payroll file. C would make us a data processor of every customer's payroll and
pension files for a few dollars of convenience, so we offer it only if a customer asks and signs for it. D is ruled
out by the free plan's per-request limits, and its paid plan breaks the no-paid-services rule.

Vercel's free plan caps how long a function may run and is for non-commercial use only, so it is ruled out too.

## What a run does

`python -m ie.host <integration folder> <raas.json> --deliver <target> --log <runlog.jsonl>`

1. Checks the owner's sign-off on the mapping as it stands (INT-015). Synthetic runs are exempt and are marked, and
   `--synthetic` is accepted only on the engine's own `out/test/raas_sample.json`. The run log's mapping hash is the
   one a sign-off names.
2. Renders the file with the generic runtime, exactly as the engine's tests do.
3. Validates it against the supplier spec. Only a file that passes is delivered: a failure, or a format with no
   validator yet (fixed-width), exits 3 and the job's alert fires.
4. Delivers it. `sftp://` reads the key from `INT_SFTP_KEY` into a short-lived ssh-agent (never onto disk) and
   refuses any server whose host key is not in `INT_SFTP_KNOWN_HOSTS`. `https://` sends a bearer token from
   `INT_HTTPS_TOKEN`. `dir:` writes to a folder, for a server with a mounted share. Files are uploaded under a
   temporary name and renamed, so a supplier never picks up half a file. A file of the same name that is already
   there is never replaced: a second file on the same day takes `--seq 2`. HTTPS redirects are refused, so the
   token never follows one. A file name part with no launch parameter is refused, never guessed.
5. Appends one line to the run log: integration, run id, status, rows, issue count and the names of the fields
   that failed, byte size and SHA-256 of the file and of the extract, the mapping hash and map version, the target
   type (not its host or path) and the time taken. Error text is fixed wording, never a message that could quote a
   value.

Fetching the extract is a step before this one: `capture/bulk.py` with the integration's RaaS report, as a
read-only service account (SEC-001 amendment: named owner, every use logged).

## Delta runs and where the snapshot lives (INT-005)

A spec with a `delta` block (schemas/interface_spec.md) can run as a true delta:

    python -m ie.host <integration folder> <raas.json> --deliver <target> --log <runlog.jsonl> --state <folder>

The host compares the extract with `<folder>/<integration>.json`, the snapshot of the last delivered run, and sends
only adds, changes and one leaver record (the spec's `delta.leaver`) for each worker who has gone. With no snapshot
yet, everyone is an add. The snapshot is saved only after the supplier has the file, so a failed delivery is sent
again next run; a run with nothing to send delivers nothing and logs `no_changes`. The run log gains `mode`, `adds`,
`changes`, `unchanged` and `leavers` (counts only). If more than half of the last run would leave, the run is
refused as a likely short extract (`--allow-mass-leavers` sends them on purpose). Before anything is delivered the
run also checks that the leaver passes the spec (every mandatory extract field is kept or set, set values are allowed
codes) and that the snapshot can be written. In CSV and fixed-width files the trailer's count and totals include the
leaver rows, because they are rows of the file.

The snapshot holds, per worker key, a SHA-256 of the record as sent and the leaver's `keep` fields (for SCIM, the
employee ID and user name). That is worker data, so the run fails if `--state` is inside any git checkout: this
repository (and so its public site), or a customer's checked-out repository. Where it lives:

| Host | Snapshot location |
|---|---|
| A. Customer's private GitHub repo | `$RUNNER_TEMP/ie-state`, restored before the run and saved after it with `actions/cache` (key `ie-state-<integration>-<run id>`, restore prefix `ie-state-<integration>-`). The cache belongs to their private repo. A cache GitHub evicts (7 days unused) only means one full send with no leavers, never a wrong delta. |
| B. Customer's own server | A folder only the service account can read, for example `/var/lib/ie-state` (mode 700), in their backups. |
| This repository | None. The reference run is a full send of synthetic data; `engine/tests/test_delta.py` runs deltas on the synthetic SCIM sample in a temporary folder. |

## The reference run in this repository

`.github/workflows/integration-run.yml` runs every Monday at 06:41 UTC, and by hand from main. It checks out a clean
copy, installs the pinned packages, and runs the PAPDIS example on the engine's synthetic extract through
`ie.host`, delivering by SFTP. The supplier's server is stood in for by a throwaway SFTP server on the runner
(`sftp_stub.sh`) that trusts only the key in the `INT_REF_SFTP_KEY` secret of the `integration-runs` environment.
The engine's synthetic extracts carry deliberate edge cases, including a blank mandatory field, so the reference
run drops the entries that fail validation and logs how many (`--drop-invalid-synthetic-rows`, refused on a real
run). The run log goes to the job summary and to a 90-day artifact. A failed run opens, or comments on, one issue
titled "Integration run failed: PAPDIS reference (INT-020)".

Until the key exists the run fails and the alert fires, so a missing or deleted key never looks green. The owner
limits the `integration-runs` environment to main (security/workflows/README.md), then runs once:

    bash engine/host/new_key.sh

It makes the key in a private temporary folder, stores it as the secret with the GitHub CLI, and deletes every
local copy. The public half is derived from the secret during the run, so nothing is committed.

`engine/tests/test_host.py` covers the same path offline, including SFTP end to end where `sshd` is installed, a
refused unknown host key, missing credentials, an invalid file not being delivered, and that no value from the
extract reaches the log.

## Running cost

At the volumes above, one integration costs 44 Actions minutes a month: $0 inside GitHub Free's included minutes,
$0.26 at the $0.006 list price. A follow-up change feeds this into `blueprint/finance/cost_model`:
- a band line for a customer's integrations (6 integrations x 22 runs x 2 minutes, $1.58 a month at list price);
- the rung "One integration run for a month", repriced from Workers Paid to Actions minutes plus a triage model call.

Replace the assumed 2 minutes with the reference run's measured job time once it has run a few times.

## Workday-side artefacts and wdcli

The generated integrations need no Workday-side deployment from CI today: the RaaS report, the integration system
user and its security group are built in the tenant by a person through the Tenant Build guided steps, and the XSLT
target is pasted into an EIB. So the Workday Developer CLI (`wdcli`) is not used now.

If the blueprint ever ships a Workday Extend app, its validate step would run on pull requests with no tenant token,
and deploy and promote would run only from main, in an environment limited to main, with the tenant token read from
that environment's secret store and never committed or printed. That would be a separate backlog row with its own
review, because a deploy writes to a tenant.

## Files

| File | What it is |
|---|---|
| `engine/ie/host.py` | The scheduled host: sign-off, render, validate, deliver, run log |
| `engine/host/reference_run.sh` | The reference run the workflow calls |
| `engine/host/sftp_stub.sh` | A throwaway key-only SFTP server on 127.0.0.1 for the reference run and tests |
| `engine/host/new_key.sh` | Makes the reference run's key and stores it as a secret (owner, once) |
| `.github/workflows/integration-run.yml` | Schedule, run log, alert |
