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
  Turning the raw extract into the assessment engine's row shape (`assessment/engine.py`) is ASM-011.
