# Runbook: a tenant pull for an assessment (SEC-020)

Every read of a customer's Workday tenant for an assessment goes through `security/pull_gate/pull_gate.py`. The
assessment connector (ASM-004) calls `open_pull` and reads only through the gate it returns. These are security's
rules; the connector only calls them.

**The project's general Workday connector is never used for an assessment pull**: not the Workday MCP connector
attached to this project, not the live tenant server at `/live/mcp`, and not the demo-tenant capture in `capture/`.
They read and write as a signed-in person, over more than one tenant. A pull uses only the customer's own read-only
integration user, for one named tenant, through the gate.

## Before the pull (the customer)

1. **Choose the packs** and print the domain list: `python3 security/pull_gate/pull_plan.py --list-packs`, then
   `python3 security/pull_gate/pull_plan.py "Org design" "Pay equity"`. Tenant health packs are chosen the same way as
   `health:<pack>` (for example `health:people_data`, or a single `HC-D-014`); each check adds the tables it names and
   the WQL sources, SOAP operations and reports its queries read (every query, joins included). A health check grants
   whole tables (the health catalogue names tables, not fields), so the notice says "every field of"; choose single
   checks where a pack reaches a table such as settlement accounts that the assessment does not need. A check the map
   places in no catalog table is listed in `not_read` and none of its sources enter the plan; a source the gate cannot
   read (not a Get_ operation, a name with spaces or `..`) is listed in `invalid_sources`. Each domain is granted **Get** (integration
   permission) and **View** (report/task permission) only. `--json` also gives the fields, the WQL data sources and
   reports, and what the catalog cannot place (`unresolved`, `no_domain_in_catalog`). A WQL data source is secured
   by a domain of its own in the tenant: name it in the run file's `data_source_domains`
   (`[{"domain": "...", "source": "wql:allWorkers"}]`), so the gate allows it and the staff notice lists it. A SOAP
   operation (`op:Service.Get_X`) adds its own domain when the KB records one (`kb/snapshot/*/apis/operations.csv`);
   every other operation, report and REST source is listed in `source_domain_unknown` (with the KB's
   `source_domain_hints` where it has one). Only read operations in the KB give a domain; a `Process:` domain is used
   only when the KB lists nothing else. Every request in a read must be that read's own source (the WQL FROM, the
   SOAP service and operation, the report name, the REST path), so a domain named for one source covers that read
   only. The gate does not compare the columns a query selects with the read's covers: the read list is reviewed
   with the notice. Look each up in the tenant (View Security for Securable Item) and name it in
   `data_source_domains` the same way, for example `{"domain": "...", "source": "op:Integrations.Get_Business_Process_Delegations"}`.
2. **Create the integration user and its security group** in the tenant (integration system security group,
   unconstrained), with exactly those domains (the gate refuses one more, and one fewer, so a cut-off export is caught), and an API client for it. The customer owns and keeps both. We hold no
   standing tenant credential.
3. **Export the group's domains** (View Security for Securable Item, or the group's domain permissions report) as
   `granted.csv` with exactly the columns `domain,permissions` (for example `Person Data: Gender,Get;View`).
4. **Write the run file** from `security/pull_gate/example/run.json`: the packs, the tenant host and name, who runs
   it, where the extract is held (the private snapshot store, `assessment/snapshots/store.py`) and the date it is
   deleted. The tenant host must be a Workday services host (`*.workday.com` or `*.myworkday.com`). It must not hold any secret; the gate refuses one.
   When a read takes more or less than the catalogue's field names suggest (every business process type where the
   plan names a performance review's fields, a row key, a field used only to filter), say so in `read_scope`: a
   short list of one-line sentences that the staff notice prints under "Exactly what this run reads" (ASM-025).
   It is part of the notice text, so changing it means issuing the notice again.
5. **Issue the staff notice**: `python3 security/pull_gate/pull_notice.py render run.json > notice.md`, send it to staff,
   then record it: `python3 security/pull_gate/pull_notice.py issue run.json --issued-on YYYY-MM-DD --issuer "Role"`.
   Changing the run file afterwards (packs, runner, store, dates) means issuing a new notice.
6. **Make a record key** the customer keeps: `python3 security/pull_gate/pull_record.py new-key`. It signs the pull
   record. We never store it. Whoever holds the key during the run could sign a different record, so when someone
   other than the customer's own staff runs the pull, the customer runs the gate on a machine they control and keeps
   the key to themselves; the outside runner gets the extract, not the key.

## The pull

Secrets are supplied for one run, in the environment of that run only, and held in memory:

| Variable | What |
|---|---|
| `WDPULL_SERVICES_HOST`, `WDPULL_TENANT` | where the credential points; must equal the run file's tenant |
| `WDPULL_CLIENT_ID`, `WDPULL_CLIENT_SECRET`, `WDPULL_REFRESH_TOKEN` | the customer's API client, or `WDPULL_ACCESS_TOKEN` from `wdcli tenant token` |
| `WDPULL_RECORD_KEY` | the customer's record key |

`python3 security/pull_gate/pull_gate.py check run.json granted.csv` lists every precondition that fails, without reading
anything. The pull stops before its first request when:

- the credential's host or tenant differs from the run file's;
- the group holds a domain outside the plan, or any permission other than Get and View;
- the staff notice for this exact run file is not recorded as issued, or is dated after today;
- the deletion date has passed, or the record key is missing.

The connector reads inside `with open_pull(config, credential, granted, transport, key, scan_paths=[store, log]) as g:`
and makes each request through `g.read(source, covers, fetch)`. A request outside a read is refused, so every request
is counted. The gate allows only the token call and reads on the pinned host (no userinfo, port, backslash or dot
segments): GET on WQL (the query's FROM must be the read's data source), RaaS or REST, and SOAP when the Body holds
exactly one `Get_..._Request`. Each read must stand for fields in the plan, from a source the plan names. Logs pass
through the gate, which removes the run's secrets, including tokens Workday issues during the run.

## After the pull

- Leaving the `with` block scans the store and the log for credential shapes and for the run's own secrets (as
  written, JSON-escaped, URL-encoded or base64, gzipped files included), refuses to sign if it finds one, and
  otherwise signs the **pull record** (`g.record`): who, when, tenant, status (`complete`, or `failed` when the run
  stopped part way), each source with the plan fields it stands for and its row count, and no worker data. The customer keeps it and checks it with
  `WDPULL_RECORD_KEY=... python3 security/pull_gate/pull_record.py verify pull_record.json`. Changing any count breaks it.
- `python3 security/pull_gate/pull_scan.py STORE LOGS` repeats the scan at any time. The repository and its history are
  scanned by gitleaks in CI (SEC-013), and `security/tests/test_pull_gate.py` scans every tracked file.
- Revoke the refresh token or let the access token expire. Delete the extract by its date
  (`assessment/snapshots/store.py purge`).
