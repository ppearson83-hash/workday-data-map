# Operating model: how the backlog keeps moving

One orchestrator (the thread "Build persona-driven product backlog") runs a loop. Personas say what they want, product managers decide what gets built, build threads build it, reviewers check it against the acceptance criteria, and what was learned goes back into the next round.

## Roles

| Role | Who | Does | Never does |
|---|---|---|---|
| Owner | Phill | Picks items, answers the open decisions, accepts or rejects finished work | Has to read agent transcripts |
| Orchestrator | Backlog thread | Runs each iteration, keeps `BACKLOG.md`, `backlog.json` and the Project status page current, proposes the next picks | Builds backlog items |
| Personas (8) | Parallel agents: CEO, CFO, CHRO, CIO, CAIO, CISO, manager, employee | Write wishes grounded in the knowledge bases; later, react to what was actually built | Prioritise or size |
| Product managers (6) | Parallel agents, one per area | Dedupe wishes, size and rank items, write acceptance criteria, own `backlog/areas/<area>.json` | Edit another area's file |
| Builders | One project thread per picked item | Build the item on a branch, open a pull request, record lessons | Mark their own item done |
| Reviewer | A fresh agent with no build context | Checks the pull request against the item's acceptance criteria only | Accept on the builder's word |

## The loop

1. **Pick.** Phill picks up to three items from "Do next". Three is the limit so that review keeps up with building.
2. **Build.** Each picked item becomes its own thread, named after the item. The thread gets the item's JSON as its brief. Items sized XL are split by the area's product manager before anyone builds.
3. **Review.** A reviewer agent that did not build the item checks each acceptance criterion and reports pass or fail with evidence. Phill sees the result on the pull request and merges or sends it back.
4. **Tick.** On merge the orchestrator sets the item to `done`, reruns `backlog/build_backlog.py` and republishes Project status. An item closed with an acceptance criterion unmet records it as `"exceptions": [{"criterion": "<the criterion, quoted>", "follow_up": "<item id>"}]` and shows as "done with exceptions" (AI-023); `backlog/tools/validate.py` fails an exception with no follow-up.
5. **Refresh.** After every three finished items, or when a new knowledge base lands (Finance is the next one), rerun the personas with one extra instruction: "here is what now exists, what do you want next and what did we get wrong". Product managers then update their area files. This is a delta, so it is far cheaper than the first run.

## Which items become threads

- P0 items that are S or M and whose dependencies are done: yes, straight away.
- Anything touching money, pay or personal data, or needing a decision listed under "Decisions needed": only after Phill has answered.
- Research and explore items: batch two or three into one thread.
- Everything else waits in the backlog. Nothing is built that is not an item.

## Cadence

- Building is continuous, with about six build threads in parallel (raised from three by the owner on 2026-12-01). Pick items that touch different files so merges do not clash.
- A persona and product manager refresh every three finished items, not on a calendar. A calendar refresh with nothing new built only reshuffles the same wishes.
- One short summary to Phill per finished item, and one "next three" proposal per refresh.

## Rules that keep it honest

- Every item traces back to persona wishes (`source_wishes`) and to evidence in a knowledge base.
- Every fact in a knowledge base carries a source: catalog, workday_docs, public_api_directory or inferred. Items built on inferred facts say so.
- Area files are the source of truth. `BACKLOG.md`, `backlog.json` and `backlog/status/status.json` are generated.
- Where two personas or two knowledge bases disagree, the product manager writes the disagreement up as a decision for Phill instead of choosing silently.
- Lessons go into `LESSONS.md` and project memory in the same turn they are learned.

## Pushing and deploying

Hosting moved to a Cloudflare Worker on the free plan on 2026-12-01 (see docs/HOSTING.md). There is no daily deployment limit.

- Only `main` deploys, through GitHub Actions. Working branches do not deploy.
- Test locally or in GitHub Actions before pushing. Run `node pipeline/publish.mjs` and the tests for what you changed.
- Batch pushes: push when a piece of work is ready for CI, not per commit.
- Merge to `main` in small batches, one item per pull request where possible.
- Every new build thread is given these rules in its brief.

## Rerunning an iteration

```
# 1. personas (parallel): each follows backlog/PERSONA_BRIEF.md and rewrites backlog/wishlists/<persona>.json
# 2. product managers (parallel): each follows backlog/PM_BRIEF.md and updates backlog/areas/<area>.json, keeping ids and statuses
# 3. bump backlog/iteration.json, then:
python3 backlog/tools/validate.py     # AI-023: schema, ids, references, open P0s, untaken wishes (reason in backlog/ledger_reasons.json)
python3 backlog/build_backlog.py       # also writes backlog/LEDGER.md: what happened to every wish, per persona
# 4. republish backlog/status/index.html with status.json to the Project status page
# 5. append an "Iteration N" section to docs/BUILD_LOG.md using the template at its top (asked, decided, built with PR numbers,
#    outcome, lessons, next). Roles not names, and no secrets, client ids, tenant URLs, emails or account names.
#    Then regenerate and republish the shareable build log page.
```

Findings already on main when the validator arrived sit in `backlog/tools/validate_known.json`. The list only shrinks: the lane that fixes one (HR for HR-029, Security for SEC-049) removes its entry and lowers `KNOWN_CAP` in `backlog/tools/test_backlog_validate.py` in the same PR. Skipped ids only warn, since threads reserve ids and PRs merge out of order.

## Modules

Decided by the owner on 2026-12-01: delivery is split into modules so about eight build threads can run at once without clashing.

- `backlog/modules.json` lists the modules, the folders each owns and which backlog items belong to it. `backlog/MODULES.md` is the generated queue per module, in build order.
- One build thread per module at a time. A thread edits only its module's folders. A change in another module's folder goes in its own pull request that the owning module's thread reviews.
- The shared core schema (`blueprint/core/`) belongs to the Platform and shared core module alone. It hands out migration numbers; other modules propose core changes through pull requests. Ask the Platform thread for a number before writing a core migration; never claim one yourself, because two threads claimed 0014 on 2 December 2026. Register at that date: 0012 SEC-028, 0013 FIN-023, 0014 HR-022, 0015 HR-027, 0016 FIN-005 (party), 0017 AI-028, 0018 SEC-029, 0019 SEC-031, next free 0020. Platform keeps the live register; this line is a snapshot.
- `backlog/` belongs to the backlog thread. Build threads report status by message and never edit area files.
- Keep every module's queue moving (owner, 2026-12-02: "keep pushing everything through", up to about eight build threads). When a module's item merges, its thread takes the next row in `backlog/MODULES.md` that is proposed and ready, starts it, and tells the backlog thread, which marks it. It does not wait to be sent a pick.

## Definition of done for every module

Set by the owner on 2026-12-01: "really nice visuals on everything" and "insights", and "it's no good having a health check item if it doesn't have the why it's important".

- **Insight, not raw data.** Every finding, check, score, chart and report line says what was found, why it matters (the risk or cost in plain words) and what to do next. A check with no "why it matters" and no "what to do" is not done.
- **Good visuals.** Anything a person looks at uses the shared design system: one palette, one type scale, one chart style, light and dark. No unstyled tables or default chart colours in a finished item.
- **One design system, owned by Platform and shared core.** It lives in `design/` (tokens, components, chart style); start at `design/README.md`. Each module moves its own pages onto the shared tokens. Other modules consume it and propose changes through pull requests.
- A reviewer checks both points before a merge, alongside tests.

## Rules that came from build threads

- A pull request that changes the Parquet files the integration engine reads (columns, tables, apis) or the map version must also rebuild the engine examples (`cd engine && python -m ie build examples/papdis examples/scim`) and commit `engine/examples/*/out`, or the `engine` CI job fails.
- Any new column in `blueprint/core/migrations` or `blueprint/{hr,finance,psa}/schema.sql` needs a row in `security/sensitivity/register.csv`, or CI fails naming the column. Run `python security/sensitivity/check_register.py` before pushing.
- Any new anonymous tool on `/mcp` must pass `anonToolViolations()` in `mcp/server.js` once SEC-017 merges: read-only, string inputs of at most 100 characters, no objects or files.
- Every `SECURITY DEFINER` function in the core or a blueprint schema pins its search path to the schema it needs with `pg_temp` last. Never use `SET search_path FROM CURRENT`: it leaves `pg_temp` searched first, so a caller's temporary table can shadow a core table. Migration 0010's leave functions had this; 0011 fixes them and carries a test for the attack.
- Any app server that connects as a `core_app` login sends `request.jwt.claims` on every connection. Since migration 0013 (FIN-023) the core refuses event writes without them. The leave demo had this gap and CI caught it.
- A new FIN row goes into `backlog/areas/finance.json` and `blueprint/finance/ledger_target/README.md` in the same pull request. A test compares the two lists, and the light backlog check does not run it. That README edit also changes the blueprint hash, so the same pull request must rerun pipeline/run.sh and commit data/. The backlog thread's status PR cannot do that, so a new FIN row is added by the Finance thread's feature PR, not by the backlog thread.
- When `main` goes red, the module that owns the failing files fixes it. Other threads wait and do not fix it in parallel.
- Owner rule, 2 December 2026: after any addition, update the architecture view. A pull request that adds or changes a module, a workflow, an external system or an AI model updates `architecture/modules.json` (the Architecture tab) in the same pull request. Since MAP-029 (PR #225) every pull request runs `python3 .github/scripts/check_architecture.py`, which fails when a tracked folder, a workflow or a model id is missing from the file and names the entry to add.
- Raw Workday exports are private (SEC-035, PR #245). After merging main, run `bash pipeline/run.sh` exactly as before: without the exports it prints "first stage skipped" and rebuilds everything else from the committed catalog tables, which is what CI does. Only to rebuild the catalog tables themselves (after changing `pipeline/build.py` or `apis.py`, or with a new export) run `PIPELINE_SOURCE_DIR=/mnt/project-files/pipeline-source/ bash pipeline/run.sh`. Never copy an export into `pipeline/source/`: the run stops if anything other than `SOURCES.json` is there, and tests fail if an export is committed.
- Site sections (AI-035, PR #264): a new module needs a `section` (Map, Check, Build, Move or Platform) in `architecture/modules.json` or `tests/test_architecture.py` fails, and a new explorer view goes in `SECTIONS` in `design/src/charts.mjs`. Brand guideline: `docs/BRAND.md`.
- Data pull requests and `data/manifest.json` (AI-042): the manifest records one hash per input tree (`blueprint/README.md`, `blueprint/core/`, `blueprint/hr/`, `blueprint/finance/`, `blueprint/psa/`, `api_fields/`, `backlog/health/checks.json`, each knowledge base) and one per output file, and the Blueprint tab is one file per pane in `data/blueprint/`. Two pull requests that change different trees and different output files touch different lines and merge cleanly with no rebuild; CI still fails on any drift between inputs and published data. These still need the backlog thread's data queue: two pull requests that change the same tree (for example both edit `blueprint/hr/`) or rebuild the same `data/*` file; any change to a `schema.sql` or a core migration, because those rebuild the shared `data/migration_coverage.*` and `data/security_crosswalk.*`; any change to pipeline code, `requirements.lock` or another file in the manifest's `pipeline.files` list (one shared code hash, which includes `blueprint/{hr,finance}/migration_map.csv`); any change to the raw export hashes; and every core migration (numbers come from the Platform thread). Prose and design edits inside one area of `blueprint/` (its markdown, seeds, tests) are the case that no longer needs a slot.
- Operating model page (OPM-001, #277): after any change under data/, rerun `python3 opmodel/build.py` and commit the result. It is not part of pipeline/run.sh, and tests/test_opmodel.py fails when the build is stale.
- Before merging, confirm the pipeline, e2e and engine check runs exist and passed on the head commit. A pull request can show "clean" with no CI at all when Actions fails to start pull request workflows (seen 2 December 2026). If they are missing, start the same workflows on the branch with workflow_dispatch and merge on those results. A dispatched e2e run always tests the live site, not the branch, so for a branch with new pages run e2e locally with `E2E_ALLOW_ARROW=1 E2E_CDN_DIR=vendor/duckdb-build`.
- Rights register (SEC-019, PR #214): every file is covered by `security/rights/register.csv`, and `python3 security/rights/check_rights.py` runs in pytest. A new published data product built by `pipeline/run.sh` adds one line, `data/<name>.*`, to `security/rights/data_files.txt`. A CSV or JSON file whose source column names a Workday source needs a row other than the catch-all, usually F-WORKDAY-DERIVED. A new linked host or source name goes into the matching source row's pattern. Copied Workday schemas go into F-WORKDAY-SCHEMAS. Our own work is Apache 2.0; Workday-derived parts stay not cleared for commercial use until the legal sign-off.
- Autonomy ceilings (SEC-006, PR #242): any new act command needs a row in `security/autonomy/ceilings.csv`, and every rule completion must name a live policy rule.
