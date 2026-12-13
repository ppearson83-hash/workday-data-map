# Tenant Atlas connector (AI-040)

One Claude connector over three layers of the same Workday tenant:

| Layer | What it holds | Cost of an answer |
|---|---|---|
| **Map** | The catalog (1,250 tables, columns, links), API operations, business process chains and security domains from the HR, PSA and Finance knowledge bases | No Workday call |
| **History** | Daily counts per source (security groups, domain policies, business process definitions, integrations, accounts, workers, suppliers, ledger accounts, sign-ons and more) from the read-only daily snapshot | No Workday call |
| **Live tenant** | The records themselves, read (and, when agreed, written) as the signed-in person | One or more Workday calls |

The connector answers from the map first, then from history, and calls Workday only for what neither holds. Every answer says where it came from.

- **URL:** `https://workday-data-map.wdmap.workers.dev/atlas/mcp`
- `/live/mcp` is the same server under its older name, so connectors already added keep working. Both paths share the sign-in, the session registry and the write ledger ([LIVE.md](LIVE.md)).
- The public, sign-in-free map MCP at `/mcp` is unchanged ([README.md](README.md)).

## Adding it to Claude

- **claude.ai:** Settings, Connectors, Add custom connector. Name `Tenant Atlas`, URL `https://workday-data-map.wdmap.workers.dev/atlas/mcp`. Click Connect and sign in to Workday. If you added `Workday map (live)` before, you can remove it: this one has every tool it had.
- **Claude Code:** `claude mcp add --transport http tenant-atlas https://workday-data-map.wdmap.workers.dev/atlas/mcp`, then `/mcp`, pick `tenant-atlas` and choose Authenticate.

## How a question is answered

```
question ──► atlas_route ──┬─ structure / security ──► map tools (describe_table, trace_chain, who_can_see)   0 calls
                           ├─ trend / recent count ──► atlas_history (stored daily counts)                  0 calls
                           └─ records / count now ───► cheapest tenant_* route, as the signed-in person      1+ calls
```

1. **`atlas_route`** takes a topic and, optionally, what is needed (`structure`, `security`, `count`, `records`, `trend`; read from the question by keywords when not given; no model is involved). It returns:
   - `answer_from`: `map`, `history` or `tenant`, and `workday_calls_estimate`.
   - `steps`: the exact tool calls to make, in order, each with its call estimate, why, and the **access level** of the API it uses (the levels of the map's underground, MAP-040: public REST, public SOAP, reports and connectors).
   - `alternatives`: other routes and what they cost (a SOAP `Get_` page is heavier than a one-row WQL read).
   - `access`: the securing domains of the data (catalog), the groups typically granted them (inferred, not this tenant's policy), and the deepest access level the steps need.
   - `history`: which stored series cover the topic.
2. **Map tools** answer structure and security questions.
3. **`atlas_history`** answers trend and change questions (below).
4. **Live tools** (`tenant_*`) fetch what only the tenant has. The usual cheapest route for a count is one WQL call with `limit: 1`, reading `total`.

### Provenance on every result

Each tool result carries a `provenance` block:

```json
"provenance": { "answered_from": "tenant", "workday_calls": 1, "apis": ["GET WQL data"],
  "acting_as": "the signed-in person (your own Workday sign-in; SEC-001)", "map_version": "map-…",
  "visibility": "Rows are limited to what your Workday security groups allow. Securing domains for this data (map): Worker Data: Public Worker Reports; …" }
```

`workday_calls` counts the HTTP calls this tool call made to Workday (each one uses API quota and, on Workday Extend, Flex Credits). Map and history answers show 0. When a live answer comes back empty, `visibility` says that this can mean no data or no access, and names the domains that decide it.

## History

### What is stored

- One point per source per daily snapshot: `rows:<source>` (rows read), `fields:<source>` (fields the data source has, so a Workday release that adds or drops fields shows), and `capture:api_calls` (calls the snapshot used).
- Counts only. No record, no value, no name. A source that failed to read that day is left out (a gap, never a zero).
- Stored in the `AtlasHistory` Durable Object (SQLite, Workers free plan), one per tenant, binding `ATLAS_HISTORY`. Never on the public site and never in the repository (SEC-003).

### How it gets there

The daily workflow `tenant-daily` (main only, 05:17 UTC) reduces the snapshot, then:

```
python3 timeline/tl.py atlas-points snap timeline/requests/daily.json atlas_points.json --run run<id>
python3 timeline/tl.py atlas-push atlas_points.json --url https://workday-data-map.wdmap.workers.dev/atlas/ingest
```

`atlas-push` signs the body with `ATLAS_INGEST_KEY`: header `X-Atlas-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(key, t + "." + body)>`. The Worker refuses a missing, wrong or older-than-5-minutes signature, a body over 64 KB, more than 600 points, and anything that is not a count with a plain name. A run id is stored once; sending it again changes nothing. The job log prints only how many points were stored. Until the secret is set, the step says so and does nothing.

CONN-002 step 3: when the daily job reads through the read broker (job `snapshot-broker`, environment `tenant-read`, no secret), `atlas-push --oidc` sends a GitHub Actions OIDC token (audience `workday-data-map-atlas`) instead of the signature. The Worker accepts it only from tenant-daily.yml on main (also as job_workflow_ref) in environment tenant-read, for a schedule or workflow_dispatch run; the same payload checks apply, and no key is needed.

The snapshot itself runs as a read-only service account owned by the project owner, with every run logged (SEC-001 amendment, 2026-12-02). The person asking Claude never triggers it.

To load an older snapshot from the private store by hand (owner only, key in the environment): `python3 timeline/tl.py atlas-points <store>/daily/snapshots/<id> timeline/requests/daily.json p.json --run <id>`, then `atlas-push` as above.

### Who can read it

| Reader | Sees |
|---|---|
| Owner role (Workday IDs in `AUDIT_READERS`) | Every series |
| Anyone else signed in | The list of series names. A series' values only when a one-row WQL read of its data source, as them, shows they can see as many rows as the series counts (within 2%). That check is one Workday call, remembered for an hour. |
| Not signed in | Nothing (`/atlas/mcp` needs a sign-in; `/atlas/ingest` only takes signed writes and returns no data) |

So a manager who sees 40 of 66 workers gets no trend for it, and the refusal does not say the stored count. Series read through a query, a time window or as events (sign-ons, user activity, integration events) and `fields:` series are owner role only.

The check is a count match on the latest point (within 2%), not proof that the person sees the same rows, and earlier points follow from it. That is enough for counts of configuration and population; anything finer belongs behind the owner role.

## Configuration

| Setting | Where | What |
|---|---|---|
| `ATLAS_INGEST_KEY` | Cloudflare Worker secret **and** GitHub Actions secret (same value) | 32 or more random characters made by the owner, e.g. `openssl rand -base64 48`. Without it nothing is stored. |
| `AUDIT_READERS` | Worker variable (already used by the write ledger) | Workday IDs of the owner role, comma separated |
| `ATLAS_HISTORY` | `wrangler.jsonc` | Durable Object binding; the deploy creates it (migration `v4-atlas-history`) |

Everything else (`LIVE_SEALING_KEY`, `WORKDAY_*`) is the live endpoint's configuration in [LIVE.md](LIVE.md).

## Limits

- Counts arrive once a day. "How many now" from history is as of the last snapshot (`last_at`); `atlas_route` uses it only when it is under 36 hours old and otherwise plans one live call.
- `need` is chosen by keywords. Pass `need` when the question is ambiguous.
- Call estimates count HTTP calls, not Flex Credits: Workday does not publish a per-call credit rate here.
- The access-check cache lives in one Worker instance for an hour, so a person whose access changes may see a series for up to an hour after.

## Tests

`node --test mcp/test/atlas.test.js` (in `npm test`) and `python -m pytest tests/test_timeline.py -k atlas`. They cover: map questions make no Workday call; count and trend plans prefer history; provenance counts calls and names APIs and domains; ingest signature, replay, size and shape checks; owner and non-owner history reads, including a partial view refused; `/atlas/mcp` metadata and challenge; Worker and wrangler wiring; the SQLite store on Node 22; the Python payload accepted by the Worker's check; the workflow step prints no values.
