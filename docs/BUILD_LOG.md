# Build log

A running, dated record of how this project was built: what was asked, what was decided, what came out of it. It is written so someone else can follow the same path with their own tenant. The reusable method is in [PLAYBOOK.md](PLAYBOOK.md); this file is the story.

Times are UTC. Names are roles: **the owner** is the person directing the work, **the coordinator** is the AI session that talks to the owner and starts work threads, **threads** are AI sessions that each own one piece of work. "A demo tenant" means a short-lived Workday development tenant; no tenant records, credentials or client ids appear here.

## How to add to this log

Append a new dated section at the bottom at the end of every iteration (one backlog pick of up to three items, or any other finished piece of work). Use this shape and keep each bullet to one line:

```
## Iteration N: <short name> (YYYY-MM-DD)
**Asked:** what the owner asked for, in their words where possible.
**Decided:** decisions made, and by whom (owner, or agent with the reason).
**Built:** what shipped, with PR numbers.
**Outcome:** what is now true, with numbers.
**Lessons:** anything that would save the next person time (also add to LESSONS.md).
**Next:** what is picked or waiting.
```

Rules: no secrets, tenant URLs, client ids, personal emails or account names; refer to "a demo tenant" and to roles. The backlog orchestrator appends a section each time it ticks items off; any thread that merges a PR outside the backlog appends one too.

---

## Day 1 (2026-12-01)

### 20:35 Starting point
- The owner shared a demo Workday tenant (already signed in in their own Chrome) and uploaded the Workday Data Cloud "Core Workday Catalog" export: about 19,300 columns across 1,250 tables, each with business object, security domains, keys and foreign-key references.
- **Asked:** "create a map of Workday data, to process, to API, to security group." The owner prefers Vercel; someone had suggested DuckDB and Parquet.
- **Decided (agent, accepted):** use both. Static site on Vercel, catalog converted to Parquet, queried in the browser with DuckDB-WASM. No database to run, so hosting is free.

### 20:41 Goal sharpened
- **Asked:** "how can we do something here so we could then have a view to build a separate HR system on a database that didn't cost money", then "or finance or PSA".
- **Decided:** the map is grouped by HR, Finance and PSA so any of the three can become the blueprint for a free-to-run system.
- First thread started: *Map Workday data for a free HR, Finance or PSA system*.

### 20:42 to 20:46 Ground rules set by the owner
- Keep a catalog of lessons learned so nothing is relearned. This became a "Lessons learned" section in project memory plus `LESSONS.md` in the repo, and a rule that every thread writes to it.
- The coordinator proposed good practices: a GitHub repo, read-only tenant access, metadata only on the public site, repeatable exports, written design decisions, small shipments.
- The owner added: small sample data is fine for examples; design an **AI-native** version, not a copy of Workday (event history as source of truth, plain-English field meaning, tool APIs for agents, security agents can reason about, agent-run processes with human approvals); computer use in the owner's Chrome is allowed; Workday's public docs are a source.
- **Asked:** "use multi agents for researching and creating knowledge bases, don't do all this alone."
- Three parallel research threads started: *Build HR knowledge base*, *Build Finance knowledge base*, *Build PSA knowledge base*.

### 20:49 to 20:56 Repo and hosting
- The agent created a private GitHub repo through computer use in the owner's Chrome. The owner only had to sign in (agents don't type passwords) and approve adding the repo to the agent's workspace.
- Vercel's GitHub app was given access to that one repo; the owner typed a 6-digit email verification code. The site was imported from vercel.com in Chrome and now auto-deploys on every push to main.
- The owner told the agents not to use a third-party Workday connector sign-in link. Rule saved: tenant reads go through the owner's own signed-in browser (and later, the owner's own OAuth sign-in).
- The owner offered: "we can make our own MCP if it helps." Planned for after the explorer was live.
- Noted: on a Vercel Hobby plan the production URL can't be put behind login, so tenant sample data stays off the public site.

### ~20:57 First explorer live
- The explorer loads all 1,250 tables in about 4 seconds, with search, table relationships, matching API operations, security domains and a SQL tab.
- **PSA knowledge base done:** 143 tables, 36 business processes, 223 API operations, 418 security domains, a starter Postgres schema of about 40 tables. Approval flows were inferred from Workday docs, to be checked in the tenant.

### 20:59 Persona-driven backlog
- **Asked:** a backlog of things that can be built, written from CIO, CFO, CHRO, CEO, CAIO, CISO, manager and employee personas, with product managers owning areas, iterated continuously.
- A backlog thread ran 8 persona agents and 6 product-manager agents in parallel (about 5 minutes in total) and produced 94 items in 6 areas, plus an operating model (`backlog/OPERATING_MODEL.md`).
- **Asked (21:03):** a "Project status" page showing the backlog with items ticked off. Published as a private artifact fed by `backlog/status/status.json`.

### 21:00 Consulting-replacement idea
- **Asked:** how to spot setup and operating-model improvements before a consultant would, using known frameworks (Gartner-style models, compensation framework design), and what product gaps that reveals.
- Thread *Design automated setup and operating model assessment*: 62 automatable checks; org design, reward and pay equity are the best starting point. Its 15 gaps were added to the backlog.

### 21:07 First three backlog items picked by the owner
- MAP-001 *Make the data pipeline reproducible*, MAP-002 *Define one knowledge base contract*, AI-001 *Build read-only map MCP server*. One thread each.

### 21:12 Integration engine idea
- **Asked:** an engine that takes a supplier specification and produces a functional design, a technical design and a built integration.
- Thread *Design spec-to-integration build engine*: first version ran end to end on a UK pension file spec and on SCIM with no code changes between them. Draft PR #6. Open point: the pension format accepts only two gender values.

### 21:17 to 21:41 Merges
- **Asked:** "merge the branches."
- PR #1 (backlog) merged 21:17. PR #3 (map MCP server, six read-only tools at `/mcp`) merged 21:20. PR #2 (reproducible pipeline: exact pins, manifest, tests, CI that fails on drift) merged 21:36. PR #4 (knowledge base contract and validator) merged 21:41.
- Every PR was checked by a fresh reviewer agent that had not built it, and merged only with green CI.
- **HR knowledge base done:** 380 tables and 40 processes, plus real security policies read from the tenant in the owner's Chrome. Running it on real data would cost about $45 a month (free hosting tiers bar commercial use or lack backups).
- **Finance knowledge base done:** 684 tables, 178 processes, 1,603 API operations; the general ledger is not in the catalog export, so that part comes from docs. It was then reworked to pass the shared contract cleanly.
- The explorer gained process, security-group and Blueprint tabs: 243 processes, 117 security groups, free Postgres schemas for HR, Finance and PSA. Recommendation: build PSA first, the smallest complete loop.

### 21:38 Connect the MCP to the live tenant
- **Asked:** hook the map's MCP up to the demo tenant so it can be questioned from Claude.
- The owner pointed the agent at the Workday developer console. Learned that development tenants get API clients from the developer console (authorization-code grant), not from the tenant's own API client task.
- Built `/live/mcp`: map tools plus 7 read-only tenant tools, with an OAuth proxy to the owner's own Workday sign-in, because claude.ai custom connectors need OAuth rather than a static key. A fresh reviewer required binding sign-in to the starting browser, per-token rate limits and refusing `.`/`..` in path arguments. PR #8 merged 22:10.
- The agent created the API client and set non-secret Vercel settings through computer use; the owner pasted the client secret, since agents don't type secrets.
- Note: the demo tenant expires a week after creation unless extended, and live tools stop with it.

### 21:52 Iteration 2 of the backlog
- Persona and PM refresh against what now existed: the backlog grew to 166 items.
- It found a privacy problem: the site serves the whole repo, so a small set of tenant security-configuration rows (configuration, not worker data) was publicly reachable. Item SEC-003 was raised and picked first.
- **Owner picked:** SEC-003 *Close public exposure of tenant data* (PR #12, draft), MAP-011 *Feed everything from one data snapshot* (PR #11, draft), HR-020 *Check blueprint schemas in one database* (PR #9, draft).
- **Owner decided SEC-001 (22:08):** agents act as the signed-in person (via OAuth or direct login), not with an identity of their own. The HR and PSA knowledge bases had disagreed on this. SEC-002 (rule-based auto-approval) is still open.

### 21:56 to 22:11 Tooling
- **Asked:** does Playwright help? Yes, for repeatable checks after each deploy. Thread *Add Playwright smoke tests*: PR #10 (open, not yet merged) with tests for the explorer and both MCP endpoints, run on PRs, after production deploys and daily.
- The Workday CLI installer was downloaded through the owner's Chrome; installing it was left to the owner.
- "Project status" now opens with a "Waiting on you" section listing what needs the owner.
- **Asked (22:11):** "create a running log of what we are doing so we can share with other people to do the same." This log and the playbook, PR to follow.

## Iteration 2: close the exposure, then foundations (2026-12-01)
**Asked:** the owner picked "Close exposure, then foundations" from the three proposed picks, then gave standing approval to take the recommended option on open decisions.
**Decided:** agents act as the signed-in person (owner, SEC-001). Autonomy policy in three tiers, rules never models for low-risk steps and a person for anything touching money or employment (recommended option, SEC-002). Only the main branch deploys; test locally or in CI; batch pushes (owner).
**Built:** SEC-003 publish only an allow-listed folder (PR #12). HR-020 load all three blueprint schemas in one database in CI (PR #9). MAP-011 one knowledge base snapshot feeds the explorer, the MCP bundle and the validator (PR #11). INT-001 integration engine (PR #6). Browser smoke tests (PR #10). A ninth backlog area, Tenant health (PR #16). Project status gained "Waiting on you" and "Not yet live" sections.
**Outcome:** 183 backlog items in 9 areas, 7 done. The site no longer publishes the repository root; source and tenant-derived files return 404. Five table name clashes between the HR, PSA and Finance schemas are now listed and baselined.
**Lessons:** a free hosting plan caps deployments per day and every push to every branch counted, so previews were switched off for working branches. A second publish boundary file broke the first one's check, so run the publish script before every pull request. Give each parallel agent its own scratch file names.
**Next:** HR-001 shared core schema, AI-017 Finance and contract ids in the map MCP, MAP-017 make the HR and PSA knowledge bases conform. Then a persona and product manager refresh.

## Iteration 3: guard what went live (2026-12-01)
**Asked:** keep iterating. After the three picked items merged, the eight personas were asked what they want next and what we got wrong, and nine product managers updated their areas.
**Decided:** the next picks follow the standing approval to take the recommended option: put the live tenant write tools under the autonomy policy (SEC-024 with AI-024), make the shared core deny by default (SEC-027), and take the demo tenant captures before it expires (TH-018). The live write tools stay on meanwhile, because only the owner can sign in and the tenant is a demo.
**Built:** HR-001 shared core schema (PR #24). MAP-017 all three knowledge base snapshots validate against the contract and CI gates on it (PR #25). AI-017 the map MCP serves Finance and contract ids (PR #26), left in progress because Finance has no documentation-sourced approver or viewer groups.
**Outcome:** 220 backlog items in 9 areas, 9 done, 230 persona wishes. Every depends_on entry is now an item id (about 160 free-text entries were replaced or moved into problem statements). The Business Central migration pipeline and the live tenant write tools, both built outside the backlog, now have items.
**Lessons:** seven of eight personas independently flagged the same thing, that write tools reached production before the write contract and with an audit line naming no person, so work started outside the backlog skips the safeguards the backlog had planned. A knowledge base can pass its contract with 0 errors and still lack the facts an item needs: conformance is not coverage. Telling each product manager to take only wishes filed under its own area stopped double claims, but neighbouring areas still wrote overlapping items (security policy and platform build), which the orchestrator links afterwards.
**Next:** SEC-024 with AI-024, SEC-027, TH-018. Then HR-021, the first usable slice: a leave request approved by a manager.
