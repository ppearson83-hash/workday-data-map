# One tenant access layer (TH-020)

`tenant_access/` is the one place that holds the rules for reading a Workday tenant:

- **`read_rules.json`** holds the read-only rules for the four read tools: a WQL SELECT, a REST GET, a SOAP `Get_` and a custom report. Each rule says which arguments are allowed and which shapes are refused.
  - `access.py` (Python) and `rules.mjs` (JavaScript) both check calls against this one file. `read_rules.mjs` is generated from it: run `python3 tenant_access/access.py build`.
  - `read_rule_cases.json` lists the cases every path must agree on. Python runs them in `tests/test_tenant_access.py` and JavaScript in `mcp/test/tenant_rules.test.js`.
- **`access.py`** reads a tenant from Python, always through security's pull gate (`security/pull_gate`, SEC-020):
  - The gate pins one named tenant and refuses a run with none. It allows only GET, the token POST and a SOAP `Get_` POST, checks each request, and signs one pull record per run.
  - Credentials come from the run's environment only (`WDPULL_*`). Sign-in reuses the connector's `Session` (`assessment/connector`), and transport, URLs and the SOAP parser are the connector's too. There is no second client.

## Who uses it

| Path to a tenant | Today | What it must change to use the layer |
|---|---|---|
| **Health checks, Python** (`health/live.py`, `health/extract.py`) | **Uses it.** `health/live.py run` reads every pack check through `access.open_reader`, and a test fails if code under `health/` opens a tenant connection any other way. `health/extract.py` scores a connector pull, which already went through the gate. | Nothing. |
| **Health page, Worker** (`health/server.mjs`) | Reads through the live MCP's read tools (`healthReadTool`), which check `tenant_access/rules.mjs`. | Nothing for the rules. Its calls are signed in as the person and are not pulls, so they write no pull record. Writing one is a separate change: see the live MCP row. |
| **Live MCP** (`mcp/live.js`, `/live/mcp`) | **Uses the shared rules.** The four read tools call `checkRead` before any request; only the map-catalogue check for SOAP operations, SOAP paging and the WQL row cap are its own. Writes stay on their own allow-list (SEC-024/025). | To log reads as pulls, it would write a pull-record-shaped line per read session, keyed by the signed-in person instead of a customer record key. That needs a security decision first, because reads today are not logged per row count. |
| **Read-only connector** (`assessment/connector`, ASM-004) | It is the base of the layer: `access.py` reuses its Session, transport, URLs and parser, and its pulls go through the same gate. | Move `HttpTransport`, `Session` and the URL helpers into `tenant/`, and have `connector.py` import them. That is a move only, with no change in behaviour. Left for a follow-up so this change does not also reshape ASM-004's tested module. |
| **Migration extractor** (INT-019, `migrate/src/workday.js`) | Has its own refresh-token client (Node) for the migration pipeline. | Read through `access.Reader`, either from a Python step or with a small Node port that calls `tenant_access/rules.mjs` and writes a pull record. It must name the tenant and the record key per run, and keep its secrets in the run environment. |
| **Bulk capture of the demo tenant** (`capture/bulk.py`, TH-018) | Has its own refresh-token client in GitHub Actions: only the token POST and GETs on WQL and RaaS. | Replace `Client` with a gate-backed Reader. That needs a pull gate run file for the demo tenant (notice, granted domains), so it waits for the owner to decide that the demo tenant gets one. |
| **Tenant Build** (`tenantbuild/tb/client.py`) | Writes to the demo tenant on purpose (TB module). | Out of scope: the layer is read-only. Its reads could use `check_read` and `Reader` later. |
| **Local pipeline runs** (`wdcli tenant token`, backlog INBOX) | Not built. | Use `assessment/connector/connector.py --wdcli`, which holds the short-lived token in memory, or set `WDPULL_ACCESS_TOKEN` for `health/live.py`. Never write the token to a file. |

## Limits

- The SEC-020 pull record holds source, fields or tables, and a row count per object. It has no query hash, so the scored snapshot carries one per check (`query_hash`) instead. Adding a query hash to the record would change security's signed format, so that is for the security thread.
- `health/live.py` reads a source only when the run's plan covers it. The plan learns the health packs from SEC-033 (`health:<pack>` in the run file), and `health_covers` takes each read's tables from it.
- The pull plan names a REST source after a `path` argument that the REST read tool does not have. The gate and this layer name it `rest:<service>/<version>/<resource>`, so a REST health check will not match its plan entry until the plan does the same. No health pack reads REST today.
