# Read-only tenant connector (ASM-004)

The connector pulls the data a chosen set of check packs needs from **one consenting tenant**. It uses the
customer's own read-only integration user and reads **only through security's gate** (`security/pull_gate`, SEC-020).
The gate decides what may be read: the domains, the tenant, the staff notice, the record. The connector only calls it.
Follow [the runbook](../../security/pull_gate/RUNBOOK.md) for the customer's steps before the pull.

The project's own Workday connectors (the MCP connector, `/live/mcp`, `capture/`) are never used for this.

## Steps

```
# 1. Show the customer what will be read, before anything else
python3 assessment/connector/connector.py preview run.json > what-we-read.md

# 2. The read list: one entry per source of the plan, with the catalogue fields it stands for.
#    Fill in the WQL text and its field list for wql: reads, the report owner and name for report: reads (the report must carry the source name, for example `compensation_review_results`, because the gate allows only that name),
#    and optionally a response_group (Include_* flags) for op: reads. Then preview the filled list.
python3 assessment/connector/connector.py reads run.json > reads.json
python3 assessment/connector/connector.py preview run.json reads.json > what-we-read.md

# 3. The pull. The secrets come from the environment of this run only (WDPULL_*, see the runbook),
#    or --wdcli takes a short-lived token from `wdcli tenant token`.
export WDMAP_SNAPSHOT_DIR=~/wdmap-private
python3 assessment/connector/connector.py pull run.json granted.csv reads.json --work ~/wdmap-work/RUNID --put
```

| What | How |
|---|---|
| Reads only | It sends GET for WQL and reports, POST only for the token call and for SOAP `Get_..._Request` bodies. `HttpTransport` refuses any other method, `soap_name` refuses any operation that is not `Get_`, and the gate refuses all of them again. `tests/test_connector.py` tries PUT, PATCH, DELETE, a REST POST and a SOAP `Put_` and expects each one refused. |
| Only the fields the packs need | Each read stands for the fields that the `data_needed` column gives for the checks naming that source (`source_covers`), and the pull refuses a read list whose `covers` differ, so the pull is what the preview showed. A WQL query must name its fields (no `*`) and list them under `fields`, which the preview shows. The preview also lists any field the catalogue names no source for (those are not read). The gate refuses a read for a field outside the plan. |
| Resumable, with row counts | Each page is written to the work folder as it arrives, and `progress.json` records pages and rows per read. Run the same command again after a failure: finished pages are not fetched again. A read whose definition changed since (query, report, operation, covers) is fetched again from page 1, a read dropped from the list leaves no data behind, and a SOAP read stops if its page count changes. Every SOAP page asks for the same as-of moment, fixed when the pull starts. The signed pull record (`pull_record.json`) holds the row count per object and nothing else about the rows; a failed run's record is kept beside it as `pull_record.failed-<time>.json`. |
| One tenant, or a recorded set | `--replay DIR` reads a recorded payload set instead of the tenant (one file per request, by `replay_key`). `--record-to DIR` keeps each tenant response in a private folder so the run can be replayed. Token responses are never kept. |
| Short-lived token | `--wdcli` runs `wdcli tenant token` and holds the token in memory. It is redacted from the log, and the gate scans the work folder and log for it before it signs. An expired token (HTTP 401, or a refused refresh token) stops the run with exit code 3 and a message to fetch a new one and rerun. HTTP 403 is reported as a missing permission. Redirects are never followed, because they would carry the token to a host the gate never checked. |
| Private | The work folder and the record-to folder must be outside the repository and any git work tree (the snapshot store's rule); keep the work folder outside the store folder too. Files are written 0600 from the first byte. `--put` puts the extract (one JSONL file per complete read), the progress file and the record into the store, frozen, until the run file's `delete_by`, and then deletes the work folder. The record-to folder holds raw tenant responses: it is scanned with the rest, and you delete it by `delete_by`. |

## Limits

- Without a `response_group`, a SOAP Get_ call returns Workday's default response groups, which can hold more than the
  read's `covers`. Set `response_group` to switch off what the packs don't need; the preview shows it.
- SOAP calls use version `v45.1` and pages of 100 rows. Rows are flattened to one level of `path.to.leaf` keys, and IDs are kept with their type (`Ref.ID_WID`).
- `op:Agent_System_of_Record.find_asor_agent_definition` is not a `Get_` operation, so it is skipped with a reason in
  the read list. Read that data with a custom report. (Hyphenated Get_ names such as
  `Get_User-Based_Security_Group_Assignments` are read: the gate allows them since security's #182.)
- The health catalogue scores a pull's WQL reads with `health/extract.py score` (TH-004, see `health/README.md`).
  Turning the worker extract into the assessment engine's row shape (`assessment/engine.py`) is `shape.py`, below.

## The gated demo pull, end to end (ASM-023)

One GitHub Actions run pulls from the Workday demo tenant (dummy data only) through this connector and the gate,
shapes the worker extract into the engine's rows, runs the people pack and leaves a sealed, private result.

| Step | Where | What |
|---|---|---|
| Request | a branch | Push `assessment/pull_requests/NNNN-<name>.json` holding `{"template": "demo-people", "reason": "..."}`. It may hold nothing else: packs, tenant and query are main's. |
| Stage 1 | `assessment-pull-request.yml` | Branch code, no secret. Hands the request file over as data. |
| Stage 2 | `assessment-pull.yml` | Main's code, in the environment `tenant-write`. `.github/scripts/handoff.py assessment-pull` checks the request; `demo_pull.py` runs the pull. |
| Stage 2, broker (CONN-004) | `assessment-pull.yml`, job `pull-broker` | When the request also names `connection` and `pin` (a service-account connection on /connections and its tenant pin): environment `tenant-read`, no Workday secret. The run file names the tenant as host `broker` and the pin; the gate checks every request as before and `connector.BrokerTransport` sends each as one read to the broker on the Worker (connections/README.md). |
| Fetch | your machine | `assessment/connector/fetch_pull.sh <run id>` unseals into `/mnt/project-files/assessment-pulls/<run id>/` and deletes the artifact. |
| Run again offline | your machine | `python3 assessment/connector/run_local.py /mnt/project-files/assessment-pulls/<run id>` |

`demo_pull.py` meets each of the gate's preconditions; the gate itself is unchanged and still decides.

- **Run file.** `demo/demo-people.json` is the template. It names no tenant. The host and tenant name come from the
  `tenant-write` secrets inside the one step that holds them, as the gate's `WDPULL_*` credential, and are masked in
  the log. The filled run file goes into the sealed artifact only.
- **Packs.** Org design, Job architecture, Reward, Pay equity and Data quality: the catalogue packs behind the
  engine's people pack. Of the plan's sources only one is read (`wql:any`, as one query on `allActiveEmployees`);
  every other source is in the read list as skipped.
- **granted.csv is asserted on the demo tenant.** It is written from the plan, because the demo API client is not an
  integration user with a group built for this plan and there is nothing to export. So the gate's comparison of
  grant and plan proves nothing in this run. A customer exports their group's domains (runbook step 3).
  Because of that, `demo_pull.py` runs only as stage 2 of the `assessment-pull` workflow (a GitHub Actions
  `workflow_run`); anywhere else it refuses before a request or a file. There is no switch to turn that off.
- **Output folder.** Checked before the first byte: outside the repository, any git work tree and any `public/`
  folder. `shape.py`'s command line applies the same rule to the files it writes.
- **Notice.** Rendered and recorded as issued on the day by "Project owner (demo tenant)". There are no staff to send it to.
- **Record key.** Made for the run, written before the pull starts and sealed in the artifact (`record_key.txt`), so
  the record of a complete or a failed pull can be verified. A
  customer makes and keeps their own key and never hands it over (runbook step 6).
- **Public log.** Step names and file names only. The gate's log, row counts, refusal detail and any tenant error
  text go to the artifact. A failed run is sealed and uploaded too (`refused.txt` or `failed.txt`).

### Shaping (`shape.py`) and the diff report

`demo/people_wql.json` maps each engine column to one WQL field, how to take the value, and the plan field it stands
for. `demo_pull.py` refuses a mapping whose field stands for nothing in the plan, so the query reads only what the
notice lists. Three of them (`job_profile.job_family`, `position.compensation_grade_profile`, `worker.hire_date`) are
plan fields the catalogue sources from a SOAP read; here they come from the same WQL query, and the preview
(`what-we-read.md`) shows the query's fields. A field the tenant does not return, and a column with no field, is
blank in every row.

`diff_report.md` lists every engine column that came back empty, partly empty or as a different type from the
synthetic tenant's. It holds column names, field names and types only (no value, count or name), so it may be
committed; `diff_detail.json` beside it holds counts and stays in the store. Known before the first run:

- `is_manager` is not read: no plan field stands for the manager flag, so ASM-JA-03 reports not assessable.
- `org` is the cost centre: the plan names no field for a worker's supervisory organisation.
- `project_span` and `combined_span` are not read (the project reads are skipped).
- `mlevel` and `rating` arrive as instances; the number at the start of the label is used. A label with no number
  is listed in `level_map_needed.json`; map it in `<store>/level_map.json` as `{"mlevel": {"<label>": 5}}` and run
  `run_local.py` again.

### Event tables (ASM-025)

Four more templates read event sources: `demo-events-bp` (business process event records, step level,
for BP-02), `demo-events-bp-instances` (business process transactions, instance level, for BP-06),
`demo-events-close` (ledger period statuses; refused before any read today, because the source has no period end
field) and `demo-events-period-closes` (ASM-029, for FIN-03: the fiscal periods and the company ids first, then the
period close events once per company, each its own gated pull; the end date is joined from the fiscal periods and the
log says the same whatever the tenant holds). A request names one of them the same way; stage 2 shapes the read with
`assessment/events/event_extract.py` and runs the events pack instead of the people pack. Offline, name the fetched
pulls of different tables and they are run together, written under the first (two reads of one table, such as the
two business process templates, are run one at a time):

```
python3 assessment/connector/run_events.py <store of the bp pull> <store of the close pull>
```

What each table is built from, and its limits (`bp_step` is step level or instance level by the source read, no
period close source has a period end yet, journals and time blocks are not shaped), is in [`../events/README.md`](../events/README.md).

### Not done here

The controls pack (`packs/controls.json`) is not run. It needs security groups, domain permissions and business
process policies as tables; this pull reads the worker extract only, and there is no shaper for those reads yet.

## Team sheets and board pack on a real pull (ASM-024)

After `run_local.py`, issue the team sheets, then build the board pack, both inside the same private store:

```sh
python3 assessment/connector/run_board.py sheets <store_dir> --issue-on 2026-12-02
python3 assessment/connector/run_board.py pack <store_dir> --today 2026-12-02
```

The pack is refused until every manager's sheet is issued for the same snapshot and the same team annotations
(`annotations.json` in the store, if any). Files are owner-only and never leave the store. Dates after the real date
are refused.
