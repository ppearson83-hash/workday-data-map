# Playbook: map an ERP's data model with a team of AI agents

How to repeat this project with your own Workday tenant (or adapt it to another ERP): turn a data-catalog export into an explorable map of **data → business process → API → security group**, use it as the blueprint for a free-to-run HR, Finance or PSA system, and expose it to AI agents through your own MCP server. The dated story of how it was done the first time is in [BUILD_LOG.md](BUILD_LOG.md); gotchas are in [../LESSONS.md](../LESSONS.md).

The first run took about two hours of wall-clock time, with the owner mostly answering short questions.

---

## 1. Prerequisites

| You need | Why | Notes |
|---|---|---|
| A Workday **data catalog export** (Data Cloud "Core Workday Catalog", xlsx) | Tables, fields, keys, FK references, security domains | Headers are on row 3; multi-value cells split on blank lines. See LESSONS.md. |
| A **demo or development tenant** you may read | Real security groups, policies and BP definitions, which the catalog lacks | Read-only. Development tenants expire (often after a week); plan around that. |
| Access to **Workday's public docs** | Business processes, web services, security domains | Every fact keeps a `source` tag: catalog, workday_docs, public_api_directory, tenant or inferred. |
| A **GitHub** account and a private repo | Version history; triggers deploys | An agent can create it in your browser; you sign in. |
| A **Cloudflare** account (we started on Vercel) | Free static hosting plus Workers for the MCP endpoints | Free plan: no deploy cap, 10 ms CPU and 50 outbound calls per request. Vercel's free plan capped deployments per day and stalled merges; see `docs/HOSTING.md`. Either way the URL is public, so keep tenant data off the site. |
| A **browser you are signed in to** (Chrome with the Claude extension) | Agents read the tenant UI, create the repo, set up hosting and the API client through computer use | You type passwords, verification codes and secrets yourself; agents never do. |
| An **AI workspace that can run parallel threads** (a coordinator session plus work threads, here Claude projects) | Research and build in parallel | Shared project memory and a shared files folder between threads. |
| Optional: a Workday **developer console** API client | Live, read-only tenant queries from your own MCP | Development tenants use authorization-code clients from the developer console. |

## 2. Operating model

### Roles

| Role | Does | Never does |
|---|---|---|
| **Owner** (you) | Sets goals, picks backlog items, makes decisions agents surface, signs in, pastes secrets | Reads agent transcripts |
| **Coordinator** | Talks to the owner, starts one thread per piece of work, routes messages, summarises | Builds things itself |
| **Research threads** | One per domain (HR, Finance, PSA), each building a knowledge base in parallel | Invent keys outside the contract |
| **Build threads** | One per picked backlog item: branch, PR, lessons | Mark their own item done |
| **Fresh reviewer** | An agent with no build context checks the PR against acceptance criteria only | Accept on the builder's word |
| **Personas** (8) | CEO, CFO, CHRO, CIO, CAIO, CISO, manager, employee write wishes grounded in the knowledge bases | Prioritise |
| **Product managers** (one per area) | Dedupe, size, rank, write acceptance criteria, own one area file | Edit another area's file |

### The loop

1. **Research in parallel.** One thread per domain builds a knowledge base (data model, business processes, APIs, security) from the catalog, docs and tenant.
2. **Agree the contract early.** Fix id formats for tables, processes, operations and domains *before* the research threads start (see [kb/kb-contract.md](../kb/kb-contract.md)). Retrofitting cost the most rework.
3. **Ship a thin explorer fast**, then add one layer (processes, security, blueprint) at a time.
4. **Backlog from personas.** Personas write wish lists, PMs turn them into items in `backlog/areas/*.json`, a script builds `BACKLOG.md`, `backlog.json` and a status page.
5. **Pick three, build three.** The owner picks up to three items; each becomes its own thread and PR. Three keeps review in step with building.
6. **Fresh review, green CI, merge.** A reviewer that did not build the item checks every acceptance criterion with evidence. Merge only when CI is green (on a free private repo nothing enforces this, so check it yourself).
7. **Tick and refresh.** Mark items done, rebuild the status page. After every three finished items, rerun personas and PMs as a delta: "here is what now exists; what next, and what did we get wrong?"
8. **Log it.** Each thread writes lessons to project memory and `LESSONS.md` in the same turn it learns them, and appends an iteration to `BUILD_LOG.md`.

Full detail: [OPERATING_MODEL.md](../backlog/OPERATING_MODEL.md), [PERSONA_BRIEF.md](../backlog/PERSONA_BRIEF.md), [PM_BRIEF.md](../backlog/PM_BRIEF.md).

### Standing rules that paid off

- Tenant access is **read-only**. Use only metadata, query and `Get_` operations.
- Agents act **as the signed-in person** (OAuth or direct login), never with an identity of their own.
- **Secrets** go straight into the host's environment settings, typed by the owner.
- **Public site = metadata only.** Publish an allow-listed folder, not the repo root (SEC-003, PR #12, in progress here).
- When two knowledge bases or personas disagree, write it up as a **decision for the owner**, don't pick silently.
- Every reply to the owner leads with the outcome or the ask. A "Waiting on you" list sits at the top of the status page.

## 3. Architecture

```
catalog export ─┐
Workday docs ───┼─► research threads ─► knowledge bases (HR / Finance / PSA, one contract)
tenant (read) ──┘                               │
                                                ▼
                                   pipeline/run.sh (pinned, reproducible)
                                                │
              ┌─────────────────────────────────┼──────────────────────────────┐
              ▼                                 ▼                              ▼
   data/*.parquet (+ .arrow)          mcp/data/map.json.gz            blueprint/*.md → schema.sql
   explorer: static site +            /mcp: read-only map tools       free Postgres designs
   DuckDB-WASM in the browser         /live/mcp: + tenant tools
              │                       via OAuth proxy to the
              ▼                       owner's own Workday sign-in
  Cloudflare static assets            Cloudflare Worker
```

- **Explorer.** `index.html` + `app.js` load Parquet with DuckDB-WASM and run SQL in the browser. No database server, so hosting is free. Keep uncompressed Arrow IPC copies as a fallback, because DuckDB-WASM fetches its Parquet extension from a CDN that some networks block.
- **Reproducible pipeline.** `requirements.lock` pins exact versions; `data/manifest.json` records source and output hashes (no timestamps). CI rebuilds and fails on any drift in `data/`.
- **Knowledge base contract.** [kb/kb-contract.md](../kb/kb-contract.md) plus `kb/validate.py`: shared id formats, alias files for process ids, manifests with sha256 per file. Unresolved keys are errors.
- **Map MCP server.** A stateless Streamable HTTP endpoint is just JSON-RPC over POST (`initialize`, `tools/list`, `tools/call`). Tools are intent-shaped: `find_object`, `describe_table`, `trace_chain`, `list_operations_for`, `who_can_see`, `compare_to_target_schema`. The map ships as one gzipped JSON bundle; no DuckDB in the function.
- **Live tenant MCP.** claude.ai custom connectors need OAuth, so the server proxies to Workday's own sign-in and seals Workday tokens inside its own (stateless). Read-only SOAP guard: the server writes the `Get_*_Request` root element itself. Bind sign-in to the starting browser, rate-limit per token, refuse `.`/`..` in path arguments.
- **Tests.** pytest for pipeline invariants, node tests for MCP, and Playwright smoke tests for the explorer and MCP endpoints after each deploy (PR #10, not yet merged).
- **AI-native blueprint.** Event history as source of truth, plain-English meaning on every field, tools for agents instead of fixed screens, security agents can reason about, agent-run processes with human approvals.

## 4. Step by step

1. Create a project with a coordinator. Give it the tenant address and the catalog export. Tell it the goal and your ground rules (section 2).
2. Ask for a lessons log on day one and a rule that every thread writes to it.
3. Let an agent create the private repo and the hosting project in your browser. You sign in and type any codes and secrets. Pick a host without a daily deploy cap (we moved from Vercel to Cloudflare Workers; `docs/HOSTING.md`).
4. Write the knowledge base contract, then start one research thread per domain.
5. Build the pipeline and a thin explorer; deploy.
6. Run the persona and PM backlog; publish a status page.
7. Pick three items at a time: pipeline reproducibility, the contract validator and a read-only MCP are good first picks.
8. Add live tenant access through your own MCP and OAuth, read-only.
9. Add smoke tests, then keep looping.

## 5. Pitfalls we hit

- **Parallel agents invent their own ids.** Fix the canonical business-process list and key formats first, or reconcile with alias files afterwards.
- **The whole repo was served publicly**, including a few tenant configuration rows. Serve an allow-listed folder.
- **Free private GitHub repos have no branch protection**, so red CI does not block a merge.
- **Timestamps in manifests** make every rebuild drift. Record hashes and source export dates instead.
- **Cloud sandboxes block some hosts** (CDNs, the agent's own deployed site). Keep local mirrors for tests and smoke-test previews in your own browser.
- **Hosting connector on a different account** than the repo can't see it. Import the project in your browser instead.
- **Brief API names go stale.** Verify operation names against the live operation catalogue, not memory.
- **Development tenants expire.** Live tools stop with them; extend or re-point before the date.
- **Shared memory files are edited by many threads.** Re-read right before writing and make targeted inserts.
- **"Free" has limits.** Free tiers may bar commercial use or lack backups; running a real system on them cost about $45 a month in our estimate.

## 6. Reusable prompts

Paste and adapt. Replace the angle-bracket parts.

**Kick-off (to the coordinator)**
> Here is a data catalog export from our <ERP> and a demo tenant I'm signed in to in Chrome. Build a map of data → business process → API → security group, hosted on a free static host (we use Cloudflare Workers) with Parquet and DuckDB-WASM. The goal is a blueprint for a free-to-run <HR/Finance/PSA> system, designed AI-native rather than copied. Rules: read-only tenant access, metadata only on the public site, keep a lessons-learned log that every thread writes to, and use parallel agents for research.

**Research thread (one per domain)**
> Build the <domain> knowledge base following kb/kb-contract.md. Cover data model (tables, columns, relationships), business processes with steps and approving groups, API operations mapped to tables and processes, and security domains and groups. Tag every fact with its source (catalog, workday_docs, public_api_directory, tenant, inferred). Validate with `python3 -m kb.validate <kb folder>` before handing over. Record lessons.

**Persona**
> You are the <CFO>. Read backlog/PERSONA_BRIEF.md and the knowledge bases. Write your wish list to backlog/wishlists/<persona>.json. Ground each wish in evidence from the knowledge bases. Do not prioritise.

**Product manager**
> You own the <area> area. Follow backlog/PM_BRIEF.md. Your neighbours own <other areas>; don't claim their items. Dedupe the wish lists, size and rank items, write acceptance criteria, and update backlog/areas/<area>.json keeping existing ids and statuses. Write disagreements up as decisions for the owner.

**Fresh reviewer**
> Review PR #<n> against these acceptance criteria only: <criteria>. You did not build it; do not trust the description. For each criterion, report pass or fail with evidence (file, line, command output). Also flag security problems and anything that would leak tenant data or secrets.

**Persona refresh (each iteration)**
> Here is what now exists: <merged items>. As <persona>, what do you want next, and what did we get wrong?

**Log update (end of each iteration)**
> Append an iteration section to docs/BUILD_LOG.md using the template at its top. Roles not names, no secrets or tenant data. Add any new lessons to LESSONS.md.

## 7. Keeping this living

- `BUILD_LOG.md` gets a new section every iteration (template at its top). The backlog orchestrator owns that; other threads append when they merge outside the backlog.
- This playbook changes when the method changes: a new role, a new rule, a new architectural piece, or a pitfall worth warning about.
- Keep both shareable: no secrets, client ids, tenant URLs or records, personal emails or account names.

## Pushing and deploying

Only the main branch deploys. Working branches make no previews. Test locally or in CI, batch pushes, and merge to main in small batches, because a free hosting plan caps deployments per day and every push to every branch used to count against it. Details: `backlog/OPERATING_MODEL.md`.

Hosting moved to Cloudflare Workers (free) because the Vercel free plan's daily deploy cap blocked merges. Deploys run from GitHub Actions on main only, then the Playwright smoke tests run against the deployed URL. Steps, limits and the cut-over for the live MCP: `docs/HOSTING.md`.
