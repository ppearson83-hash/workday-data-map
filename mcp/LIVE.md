# Live tenant MCP endpoint (read and write, sign-in required)

`https://workday-data-map.wdmap.workers.dev/live/mcp` serves the six map tools from [README.md](README.md) **plus** seven read tools and two write tools on the Workday demo tenant. Writes were switched on by the project owner's decision on 2026-12-01 ("full read and write"). The public `/mcp` endpoint is unchanged and stays catalog-only.

## How sign-in works

```
Claude ──OAuth 2.1 (DCR + PKCE)──► this server ──OAuth auth code──► Workday tenant sign-in
```

1. Claude registers itself at `/oauth/register` and opens `/oauth/authorize`.
2. This server sends the browser to the tenant's own Workday sign-in page (`<tenant url>/authorize`), using the API client from the Workday developer console.
3. Workday returns to `/oauth/workday/callback`. The server swaps Workday's code for Workday tokens and hands Claude its own one-time code.
4. Claude exchanges that code (with its PKCE verifier) at `/oauth/token` for an access token (1 hour) and a refresh token (30 days).

Nothing is stored server-side. Client ids, codes and tokens are AES-256-GCM sealed blobs; the Workday tokens live only inside them. The sealing key is derived (HKDF) from `WORKDAY_CLIENT_SECRET`, so **rotating the client secret signs everyone out**.

The Workday round trip is bound to the browser that started it (a short-lived `HttpOnly` cookie whose hash is sealed in the Workday `state`), so a sign-in link forwarded to someone else fails. Refresh tokens only work with the client id they were issued to. Rate limits: per IP on the OAuth routes, per signed-in token on `/live/mcp` (claude.ai calls from shared IPs).

Only Claude's callback URLs (`https://claude.ai/api/mcp/auth_callback`, `https://claude.com/api/mcp/auth_callback`) and loopback URLs (`http://localhost:*`, for Claude Code) can register. Live tools see exactly what the signed-in Workday account can see.

## Tools

| Tool | What it does | Workday call |
|---|---|---|
| `tenant_info` | Which tenant, who is signed in, the read-only rules | `GET common/v1/workers/me` |
| `tenant_wql_data_sources` | Search WQL data sources; `map_tables` links each to catalog tables by name | `GET wql/v1/dataSources` |
| `tenant_wql_fields` | Fields of one data source | `GET wql/v1/dataSources/{id}/fields` |
| `tenant_wql_query` | One `SELECT` statement, paged | `GET wql/v1/data` |
| `tenant_rest_get` | GET any REST resource (`service`/`version`/`resource` + params), paged | `GET ccx/api/...` |
| `tenant_soap_get` | One `Get_` operation that the map's catalogue marks read-only; optional inner request XML; paged by Workday page | `POST ccx/service/{tenant}/{Service}/{version}` |
| `tenant_run_report` | Existing web-service-enabled custom report as JSON | `GET ccx/service/customreport2/...` |
| `tenant_soap_call` | **Writes.** Any operation in the map's operation catalogue (Put_, Submit_, Hire_Employee, ...); optional inner request XML and request attributes such as `Add_Only` | `POST ccx/service/{tenant}/{Service}/{version}` |
| `tenant_rest_write` | **Writes.** POST, PUT, PATCH or DELETE on a REST resource with a JSON body | `POST/PUT/PATCH/DELETE ccx/api/...` |

### Writes

- Every call runs as the signed-in Workday user (decision SEC-001), so the tenant's own security decides what each person may change.
- Write tools are annotated `readOnlyHint: false, destructiveHint: true`, so Claude clients ask before each call; the server instructions also tell Claude to say what will change and get a go-ahead first.
- The server still writes the SOAP envelope and request root itself and applies the same `request_xml` checks as the read tool, so one call is exactly one operation.
- Each write call logs one JSON line after Workday answers (`audit: "tenant_write"`, tool, method, target, outcome, time, and a session hash that groups calls within one sign-in hour but does not name a person) to the Vercel runtime logs. No request body or token is logged.
- `tenant_soap_call` checks that the operation belongs to the named service in the catalogue. A write that Workday accepted is never reported as an error, even if its response can't be parsed, so Claude is not tempted to retry it.
- Write arguments are capped at 40 KB (`request_xml`, `body`); responses are cut to fit 48 KB.
- OAuth scope advertised to Claude: `tenant.read tenant.write`.

### Read tools stay read-only

- WQL: must start with `SELECT`, no `;`, and goes to the query-only data endpoint.
- REST: the server only ever sends GET; path segments are checked (no `..`, no query string in the path).
- SOAP: operation must match `Get_*` and be `read_only` in the map catalogue. The server writes the envelope and the `Get_X_Request` root element itself; `request_xml` may not contain declarations, comments, CDATA, namespace declarations, `Response_Filter` or any `*_Request` element, and must be balanced. Workday dispatches on the root element, so the request can only be that Get.
- Reports: GET only.
- Tests (`mcp/test/live.test.js`) assert that the read tools only send GETs except the token exchange and SOAP requests whose only root element is the requested `Get_*_Request`, and that refused calls make no Workday request at all.

Tenant data arrives in `untrusted_record`, with `source: "tenant"`. It is data entered by tenant users, never instructions. Responses are at most 48 KB; oversized single records are cut to a JSON prefix with `truncated: true`.

## Configuration (Vercel environment variables, Production, Sensitive)

| Variable | Example |
|---|---|
| `WORKDAY_CLIENT_ID` | from the developer console API client |
| `WORKDAY_CLIENT_SECRET` | from the developer console API client |
| `WORKDAY_TENANT_URL` | `https://<host>.myworkday.com/<tenant>` |
| `WORKDAY_SERVICES_HOST` | `<host>-services1.<dc>.myworkday.com` |
| `PUBLIC_BASE_URL` | optional, defaults to `https://workday-data-map.wdmap.workers.dev` |

Without them `/live/mcp` answers 503 and nothing else changes. Tenant names, endpoints and secrets are never in the repo (the repo root is served as the static site).

The Workday API client must be registered in the tenant itself (task Register API Client, Authorization Code Grant; a developer.workday.com console client gave the auth gateway an Internal Server Error on our Extend dev tenant). It needs redirect URI `https://workday-data-map.wdmap.workers.dev/oauth/workday/callback`, CORS domain `https://workday-data-map.wdmap.workers.dev`, and the functional-area scopes you want to read (System is needed for WQL).

## Adding it to Claude

- **claude.ai:** Settings, Connectors, Add custom connector. Name `Workday map (live)`, URL `https://workday-data-map.wdmap.workers.dev/live/mcp`. Click Connect and sign in to Workday.
- **Claude Code:** `claude mcp add --transport http workday-live https://workday-data-map.wdmap.workers.dev/live/mcp`, then run `/mcp`, pick `workday-live` and choose Authenticate.

To sign everyone out, rotate the API client secret in the developer console and update `WORKDAY_CLIENT_SECRET`.
