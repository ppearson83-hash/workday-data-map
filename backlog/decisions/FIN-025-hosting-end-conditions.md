# FIN-025: the events that end free hosting

**Written 2026-12-02 by the Platform module. Signed off 2026-12-02 under the owner's standing approval**
("Make all the decisions you can", "Keep auto pushing I don't want to be asked", 2026-12-02 00:34 UTC). The owner
can revisit it on the project status page; until then threads follow it as written.

## The decision, with its end conditions

The public site, `/mcp` and `/live/mcp` run on the **Cloudflare Workers Free plan**
(https://workday-data-map.wdmap.workers.dev), deployed from `main` by GitHub Actions only after CI passes (SEC-018).
The repository is private on **GitHub Free**. Vercel Hobby (https://workday-data-map.vercel.app) is kept only
until cut-over and is not to carry anything new.

Free hosting is allowed **only while none of the triggers below has fired**. When one fires, the plan it forces is
bought before the event is allowed to happen (or, for a limit trigger, the same day it is first hit). Free to run
is a promise about the customer's bill, not a constraint on ours.

## Triggers

Each row names the event in terms a reviewer can observe, the clause or limit that makes it a trigger, the plan
it forces, the price line, who decides, and what must be true before the event is allowed.

| # | Trigger (observable event) | Why it is a trigger (clause or limit, read 2026-12-02) | Plan it forces | Monthly cost | Decides | Must be true first |
|---|---|---|---|---|---|---|
| T1 | A sign-in to `/live/mcp` by any account other than the owner's (the SEC-024 named audit shows a second user id) | The live server writes to a tenant as the signed-in person (SEC-001). With a second person, a bypass of the CI gate (anyone with write access can push to `main`, see `.github/CI_GATE.md`) becomes a risk to someone else's data. GitHub Free gives "Repository rules" only for public repositories (https://github.com/pricing); protected branches are a Pro/Team feature for private repos (https://docs.github.com/en/get-started/learning-about-github/githubs-plans) | **GitHub Team** (repository rules, required reviewers and status checks on the private repo) | $4 per user (github.com/pricing). FIN-004 line `source_control_seats` (seats x $4, to be added after PR #38) | Owner | Branch protection on `main` switched on as listed in `.github/CI_GATE.md`; SEC-024 audit log in place; the second person's tenant access approved in Workday |
| T2 | The first paid assessment, invoice or other commercial use of anything served from the site or the live server | Vercel Terms section 4: "You shall only use the Services under a Hobby plan for your personal or non-commercial use." (https://vercel.com/legal/terms). Cloudflare Workers Free has no such clause, but its hard daily cap ("a daily request limit of 100,000 requests, resetting at midnight UTC", https://developers.cloudflare.com/workers/platform/limits/) would cut off a paying customer mid-day | **Vercel retired** (cut-over finished and the Vercel project deleted), and **Cloudflare Workers Paid** | Workers Paid: "a minimum charge of $5 USD per month" with 10 million requests and 30 million CPU ms included (https://developers.cloudflare.com/workers/platform/pricing/). FIN-004 line `workers_base` in blueprint/finance/cost_model (PR #38), with `cf_workers_requests_included` and `cf_workers_cpu_included` | Owner | Nothing paid is served from Vercel; Workers Paid active; FIN-004 cost model has the line |
| T3 | The first real personal data (a tenant that is not a demo or sandbox tenant, or a file with real people in it) reaches the live server, the Worker or any CI job | SEC-014 production gate. The free plans carry no data processing commitment we have reviewed; the 10 ms CPU and 50 subrequest limits (Workers limits page above) force chunked work that is harder to audit | **Cloudflare Workers Paid** and **GitHub Team** as minimum; a reviewed data processing addendum for both | $5 plus $4 per user. FIN-004 lines `workers_base` and `source_control_seats`; DPA cost pending, no line yet | Owner, with the Security module's SEC-014 check | SEC-014 passed; DPAs read and accepted; T1's conditions met |
| T4 | A limit is hit in normal use: the Worker returns Cloudflare error 1027 (daily request limit) or 1102 (CPU exceeded), or a request needs more than 50 subrequests and cannot be split | Workers Free: 100,000 requests a day, "10 ms" CPU per request, "50" subrequests; Paid: no daily request limit, up to 5 minutes CPU, 10,000 subrequests (limits page above) | **Cloudflare Workers Paid** | $5, FIN-004 line `workers_base` | Owner (Platform records the error and date here and asks the same day; spending is never covered by standing approval) | The FIN-004 cost line exists |
| T5 | GitHub Actions minutes for the month run out while the repository is private (the 2,000 minutes of GitHub Free). Fired once on 2026-12-02 (checks stopped about six hours); the repository was then made public, where standard runners are free | github.com/pricing: Free "2,000 minutes/month" for private repositories; public repositories use standard GitHub-hosted runners free | **GitHub Team** (3,000 minutes) or pay-as-you-go minutes, only if the repository goes private again | $4 per user, or metered. FIN-004 line `source_control_seats` | Owner | The weekly `actions-usage` workflow (`.github/workflows/actions-usage.yml`, AI-031) reports minutes against the 2,000 budget in `.github/CI_GATE.md`; keep under it before making the repository private |

## Already fired as of 2026-12-02

| Trigger | Fired? | Evidence checked |
|---|---|---|
| Vercel Hobby deploy limit ("Deployments per day": Hobby 100, https://vercel.com/docs/plans/hobby) | **Yes, 2026-12-01.** Previews used up the daily cap and held back merges (`backlog/waiting.json`). Answer taken: move to Cloudflare Workers Free (PR #28), not Vercel Pro | `backlog/waiting.json`, PR #28, `docs/HOSTING.md` |
| T1 outsider sign-in | No | The Workday API client is registered for the owner's use only and the owner is the only project member. Not yet checked against the SEC-024 audit log, which went live with PR #35; recheck there |
| T2 commercial use | No | No assessment has been sold; the People assessment (PR #30) runs on the demo tenant only |
| T3 real personal data | No | The only tenant is the Workday Extend demo tenant (expires 2026-12-08); tenant examples stay local-only (PR #29, SEC-003) |
| T4 Cloudflare limit hit | Not observed | The /health run is chunked to stay under 50 subrequests (owner's decision, 2026-12-01). No 1027 or 1102 errors have been reported |
| T5 Actions minutes | **Yes, 2026-12-02** | About 1,300 runs in two days used up the included minutes and every job stopped for about six hours. Fix: billing, then the repository was made public, and AI-031 cut runs (path filters, cancelled superseded runs). Now tracked by `actions-usage.yml` |

## How to use this record

- Before a change that could fire a trigger (adding a user, quoting a price, connecting a real tenant), check this
  table first.
- When a trigger fires, add the date and evidence to the "Already fired" table in the same pull request that
  records the plan bought.
- Prices here are list prices read on the date above; the FIN-004 cost model (blueprint/finance/cost_model) owns
  the priced lines and their updates. Actions minutes on the free allowance are priced there only as `backup_job`.
