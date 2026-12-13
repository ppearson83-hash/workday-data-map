# Tenant timeline (TH-024)

Shows how a Workday tenant changes over time. It starts with one read-only snapshot a day and is built so the
same pieces take hourly runs later. Snapshots, diffs and the timeline page are tenant data: they live only in the
private store (`/mnt/project-files/tenant-captures/daily/`, or any folder outside this repository) and are never
committed or published (SEC-003). This repository is public, so everything that leaves GitHub Actions is sealed.

```
 GitHub Actions (main, 05:17 UTC daily)            private store (owner's side)
 ┌──────────────────────────────────────────┐      ┌───────────────────────────────────────────────┐
 │ tl.py prepare  daily.json -> window       │      │ tl.py ingest  download, unseal, verify         │
 │ capture/bulk.py   token + GET only        │ .cms │   daily/snapshots/<stamp>_run<id>/             │
 │ tl.py reduce   merge, sort, minimise      │ ───► │ tl.py diff    daily/ledger/<to>.jsonl          │
 │ seal.sh        CMS AES-256 to recipient   │      │               daily/timeline.json  (the feed)  │
 │ upload sealed/snapshot.cms (14 days)      │      │ render.mjs    daily/timeline.html (local page) │
 └──────────────────────────────────────────┘      └───────────────────────────────────────────────┘
```

## What is snapshotted

`requests/daily.json` lists 36 sources (monthly ones carry `days_of_month`). Each has a `domain` (security, agents, integration, business_process,
finance_setup, people, health, activity), the modules it `feeds`, and a `mode`:

| Mode | Kept | Used for |
|---|---|---|
| `full` | Every field. Fields whose name looks personal (name, e-mail, phone, address, birth, bank, pay...) are replaced by `h:<sha256 prefix>` | Configuration: groups, domain policies, BP definitions, integrations, certificates, agents, tokens, companies, cost centers, ledger accounts |
| `hashed` | The key, a hash of the whole row, and only the fields named in `keep` | People and suppliers: change and volume are seen, values are not kept |
| `events` | Rows inside the run's window (`{since}`/`{until}`, 26 hours so runs overlap), de-duplicated by key | Sign-ons, integration events |

Sources marked `per_account` (user activity, audit trail) are read once per account seen in that run's sign-ons
(`tl.py expand`, at most 300 accounts) and folded back into one source.

Each source's field list is kept too, so a Workday release that adds or drops a field shows as a `schema` change.
`volatile` lists fields that move without meaning a change (last sign-on, last activation).

## The change ledger

`daily/ledger/<snapshot>.jsonl` has one row per difference between a snapshot and the one before it:
`added`, `removed`, `changed` (with each field's old and new value), `event`, `schema`, or `not_compared` when a
source failed in either snapshot, so a gap is never read as "nothing changed". Rows carry `from`, `to`, `at`,
`source` and `domain`. The ledger is written once per pair and never rewritten. `timeline.json` summarises it per
run and domain; other modules read that file or the ledger, never the tenant.

| Reader | Reads |
|---|---|
| Tenant health score (TH-026) | each snapshot as a replay input, so the score has a trend and every move has ledger rows behind it |
| Who-can-see drift (TH-027) | the domain security policies of each snapshot: `timeline/access_drift.py` (below) |
| Process maps (TH-028) | business_process rows: which maps went stale |
| Integration engine value maps, Dynamics reconciliation (TH-029) | finance_setup rows and per-day counts |
| Agent usage and per-user audit timeline (TH-030) | sign-ons, OAuth tokens, agent definitions and registrations |
| Assessment | people and finance volumes per date; a snapshot can be frozen with `assessment/snapshots/store.py` |

## Health score per snapshot (TH-026)

`python3 timeline/health_trend.py <store>` scores every daily snapshot with the Tenant Health packs, the same way
`health/capture.py score` scores a capture store: each snapshot becomes a temporary bulk store, and the tenant's
settings come from the newest dated capture with a `tenant_settings.json`. Every snapshot is rescored on every run,
so the whole line is under today's scoring version. It writes `daily/health_trend.json` (score, band and check
statuses per snapshot, and every move of 5 points or more with the checks that changed and the ledger rows of the
sources they read); `render.mjs` adds it to the page.

People and account snapshots are hashed, so `reduce` also keeps the fields the packs read from them
(`health_fields.py`, worked out from the packs themselves). Those fields are listed as `health_fields` in the
manifest and never diffed. Only a field a pack compares by value (WHERE, fail_when, join) and that is not personal
keeps its value; every other one is hashed with empties left empty, enough for `is empty`. A check that compares a
personal field, reads a field the run skipped, or reads a filtered source is not answered from the snapshot. The
manifest records each snapshot's own `keep`, so a later request change never rewrites the trend.

## Health at each Workday release (TH-015)

`health_trend.py` also tags every point with the tenant's service version (`currentOMSVersion` on the configuration
rows, `health/release.py`). A run on a new version, or on a store's first snapshot, is a release run with the release
id `<environment>:<version>` (`production` unless the snapshot manifest says `"environment": "preview"`), shown as
its own row on the page. Checks marked "at each Workday release" in the catalogue (deprecated fields, Tenant Analyzer,
version drift) take their result from release runs only and carry it until the next release. A run that could not be
scored (no source readable, more than half the sources failed, or scoring raised) is recorded as `run_status: error`
with the previous score kept, never as a lower score. `releases` in `health_trend.json` lists, per release, the checks
whose status changed between the last run before it and the release run. The daily task that runs
`health_trend.py` (TH-026) is the schedule: per extract every day, and on the release trigger when the version moves.

## Who-can-see drift (TH-027)

`python3 timeline/access_drift.py drift <store>` writes `daily/access_drift.json`: for each pair of snapshots, per
security domain, the groups that gained or lost view (view-only, get-only, modify, put) or modify (modify, put), and
`reach`, the groups' membership counts that day. A pair where the policy source failed is `not_compared`, and the
next good day is compared with the last good one. `python3 timeline/access_drift.py who-can-see <store> <domain>
--as-of YYYY-MM-DD` answers from the newest good snapshot captured on or before that day and names it. `render.mjs`
adds the drift table to the page. The snapshots hold no group membership list, so drift is per group, not per
account; the public `who_can_see` MCP tool stays catalogue-only (SEC-003).

## Process maps and finance drift (TH-028, TH-029)

`tl.py diff` also runs `bp_versions.py` and `finance_drift.py` on the ledger it just wrote, so a change shows in
the same daily run:

- `daily/process_maps.json` / `.md`: each changed business process definition with a step-level diff (steps,
  conditions, groups, initiation, due dates, notifications; old and new side by side) and the L4 map of its process
  in `data/process_model.json`, with that map's L5 steps, flagged stale since the run that saw the change.
  Processes the model does not hold are listed under `unmatched`.
- `daily/finance_drift.json`: for each value map in `<store>/value_maps/*.json` (a customer's codes are private
  configuration, never committed), the reference ids Workday has that the map lacks (`unmapped`, with the day each
  was added) and mapped ids Workday no longer has; a reconciliation row per snapshot date and finance source with
  the Workday count beside the Business Central count from `<store>/migration/bc_counts.json`; and ledger changes per
  day. `finance_drift.py <store> --check` exits 1 on any unmapped id.

## Frequency, deltas and retention (TH-031)

Sources marked `"frequency": "hourly"` in `requests/daily.json` (sign-ons, integration events, business process
events) are also read every hour at :47 (the Worker cron dispatches `tenant-daily` with `frequency=hourly`; that
run reads only those sources over a 2-hour window). The daily run still reads every source. Events land once in the
ledger however often the windows overlap (TH-030).

`python3 timeline/tl.py store <store>` applies retention (every daily snapshot for 90 days, then the first of each
ISO week; hourly snapshots for 14 days; the ledger is never pruned) and stores each source of a snapshot as a line
delta against its week's first daily snapshot when that saves half the file. Readers go through `tl.blob()` /
`tl.load()`, which rebuild and check the sha256. On the demo store (22 snapshots) this took 406 MB to 178 MB with
identical health scores, which puts 90 days of dailies at roughly 750 MB; an hourly snapshot is about 8 KB
(14 days of them, about 3 MB). Hourly snapshots are left out of the health trend and of the page's daily charts:
their event counts fold into the next daily pair.

Since 2026-12-13 lists of people on organisation rows (`allEmployees`, `...Workers` fields on companies and cost
centers) are hashed like other personal fields, so the first diff after that shows every such row as changed once.

## Running it

```
# one-off: the key pair (the certificate is committed as timeline/recipient.pem; the key stays private)
openssl req -x509 -newkey rsa:4096 -nodes -keyout <store>/../.keys/timeline_key.pem -out timeline/recipient.pem -days 3650 -subj "/CN=wdmap tenant timeline seal"

python3 timeline/tl.py ingest <store> --key <key>   # pulls every new tenant-daily artifact, then deletes it from GitHub
python3 timeline/tl.py diff <store>                 # ledger + timeline.json + process maps + finance drift
python3 timeline/tl.py store <store>                # retention, then weekly-base deltas
python3 timeline/health_trend.py <store>            # daily/health_trend.json (TH-026)
python3 timeline/access_drift.py drift <store>      # daily/access_drift.json (TH-027)
node timeline/render.mjs <store>                    # daily/timeline.html
python3 timeline/tl_synthetic.py /tmp/tl               # a synthetic week, for tests and the mockup
```

A run by hand: Actions, tenant-daily, Run workflow (main only). More often: add cron lines to
`.github/workflows/tenant-daily.yml`; nothing else assumes daily. Rotating the key: make a new pair, commit the
new certificate, keep the old key until every artifact sealed to it has been ingested.
