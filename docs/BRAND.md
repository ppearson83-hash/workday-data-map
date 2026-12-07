# Brand and site structure (BRAND-001)

The product grew from one data map into about twenty modules. This page sets how it is named, organised and
presented, so every new page lands in the right place and looks like the rest. Decided 2026-12-02.
The design system (`design/`, see `design/README.md`) implements it; this page says why and when.

## 1. Name

**Tenant Atlas**: *the open map of Workday, and the tools to check it, rebuild it and move off it.*

- The umbrella brand is Tenant Atlas. "Workday data map" now names one part of it: the Map section and its data.
- Use "Workday" only to say what the tools work with ("for Workday tenants"), never as part of our name, logo or colours.
- Every page carries the footer from `siteFooter()`: an independent open-source project, not affiliated with or endorsed by Workday, Inc.
- The repository, domain and file names keep `workday-data-map`. Renaming them would break links for little gain.

## 2. Structure: five sections, named for the job

People arrive with one of five jobs. The top row of navigation is those jobs, never a list of modules.
The list lives in one place, `SECTIONS` in `design/src/charts.mjs`, and every page's nav reads it.

| Section | The job | Opens on | Pages and modules in it |
|---|---|---|---|
| **Map** | Understand Workday | `#overview` | Overview, Data map (with its Underground layer), Tables, Processes, Process map, Security, Integration types, Coverage, SQL. Module: data map and knowledge bases |
| **Check** | Assess a tenant | `#check` | Overview, Health checks, Process scores and What-if planner (mock-ups on sample data), private `/health`. Modules: tenant health, capture and snapshots, people assessment, usage and API forecast, agents and activity |
| **Build** | Blueprint a replacement | `#build` | Overview, Blueprint, Operating model. Modules: HR, Finance and PSA blueprints, operating model, integration engine, tenant build |
| **Move** | Migrate off Workday | `#move` | Overview. Modules: Business Central migration, Microsoft Fabric, staging contract |
| **Platform** | How it works and how to connect | `#platform` | Overview, Architecture, private `/connections`. Modules: explorer, plain-English SQL, map and live MCP, security controls, hosting and CI, backlog |

Rules:

1. **Sections on top, pages in the rail** (NAV-002). The header is one row: brand, the five sections, Find a page,
   theme. The current section's pages sit in a side rail beside the page (on screens under 960px, a "pages" bar
   under the header that opens the same list; on phones the five sections are a second header row). A breadcrumb
   above the page says where you are (Section › parent page › page). A third level lives inside the page (a list and
   a detail, or segmented tabs), never in the header. No hover menus: nothing opens over the page until it is clicked.
2. **Every section opens on an Overview.** The Map overview is the data overview; the other four list their modules
   as cards, built from `architecture/modules.json`. A module appears there when its entry has `"section"`.
3. **Every module belongs to exactly one section.** Pick the section by the job a person does with it, not by where the
   code lives. `tests/test_architecture.py` fails if a module has no section.
4. **URLs never break.** Every page keeps its `#<id>` hash. New sections add pages; they never rename old ones.
5. **Private pages say so.** Pages behind a sign-in (`/health`, `/connections`) use the same header with their section
   current and a breadcrumb, and say in the eyebrow that they are private.
6. **Six pages per section at most** in the rail, Map excepted (nine). When a section needs a seventh, split it or fold
   two pages into one with in-page tabs, or fold a page under a parent page (`FOLDED` in `design/src/charts.mjs`): it
   keeps its URL and section, is listed indented under its parent in the rail (not as a page of its own), stays in Find a
   page and All pages ("in <parent>"), and its parent view links to it. `tests/test_menu_limits.py` fails when a section is over the limit. (Pages outside the explorer, such as `/health`, use `siteHeader`: a click on a section opens its overview, and its menu of pages opens only for keyboard focus.)
   Folded so far (MAP-036): `#flows` (Process map) and `#cards` (Task cards) under `#processes`, because the first
   draws one process from that list end to end and the second prints a manager's steps for one; `#lineage` (Money
   trail, MAP-015) under `#processes` too, because it follows the order-to-cash and procure-to-pay processes from table
   to table; `#mydata` (Data about
   you) under `#security`, because it answers the Security view's question for one person's own data; `#coverage`
   under `#overview` (the map in numbers), because it is one more number about the map: how much of the catalogue the
   knowledge bases explain. Map's rail also lists two `EXTRAS` deep links (Underground and Apps built on
   Workday) under "More in Map", and they count towards its nine entries.
7. **Every page can be found three ways** (NAV-001, NAV-002): the section's **rail** (its pages, folded pages under
   their parent, then "More in <section>" for its `EXTRAS` and All pages), **Find a page** (press `/` or Ctrl+K; each
   hit with one line on what it is for) and **All pages** (`#sitemap`, linked from every footer and every rail). All three read `SECTIONS`, `PAGES` and `EXTRAS` in
   `design/src/charts.mjs`, so a new page needs a one-line `PAGES` entry. Things people look for inside a page
   (a map layer, a private sign-in page) go in `EXTRAS` with a deep link.
8. **Long pages say what is on them; every page says what is next** (NAV-003). A page with three or more `h2`
   parts gets **On this page**: a right-hand column from 1280px, a folded list above the page below that. It is built
   from the page's own `h2` headings, so give each part an `h2` with a plain name (headings inside cards, insights,
   charts and task cards are left out). Every explorer page ends with **Previous** and **Next**, which walk every
   page in `SECTIONS` order across sections, so a first-time reader can go through the product page by page. Nothing
   to add for a new page.

## 3. Look

**Colour.** One accent blue for actions, links and the current page. Status colours (good, warning, serious, critical)
only for state, always with an icon and a label. Chart series in their fixed order. Each section has one identity colour,
used only as a small dot in the nav and a 3px rule on its cards, never on text:

| Section | Identity colour token |
|---|---|
| Map | `--series-1` (blue) |
| Check | `--series-3` (green) |
| Build | `--series-7` (violet) |
| Move | `--series-2` (orange) |
| Platform | `--series-muted` (grey) |

**Mark.** `brandMark()`: an accent tile holding a 3 by 3 grid of points with one route through it, ending in a pin.
A map, a path through it, a destination. Use it at 22px in the header; never recolour it or put the Workday logo near it.

**Type.** Inter for text, JetBrains Mono for ids, SQL and code. Sentence case everywhere, including buttons and tabs.
Page titles use `ds-title`; the eyebrow above starts with the section ("Check · Module usage"), then "Private" for
signed-in pages ("Check · Private · read-only"). `tests/test_eyebrows.py` checks every page with a hero.

**Buttons.** Three weights, all from the design system (`ds-btn`), so a reader always sees the next step:

| Weight | Class | Looks like | Use for |
|---|---|---|---|
| Primary | `ds-btn ds-btn--primary` | Filled accent, on-accent label, soft accent shadow, lifts on hover | The one next step on a view ("Open the full Workday solution", "Run checks"). At most one per card or view. |
| Secondary | `ds-btn` | Accent outline and accent label on the surface, tints on hover | Other real actions beside the primary ("Export", "Expand all"). |
| Ghost | `ds-btn ds-btn--ghost` | Accent text only, underlines on hover | Quiet moves: back, cancel, "All models". |

Put the primary first in a row and the ghost last. Primary and secondary labels start with a verb; a ghost link may
name where it goes ("All models"). Choices that switch what a view
shows are a segmented control (`ds-segmented`), not buttons, and sit above the content they switch.

**Light and dark.** Every page works in both and at 390px wide. Check all three before opening a pull request.

## 4. Voice

- **Plain English, insight first.** Say what we found, why it matters and what to do (the `insight()` rule).
- **Name things by what they do for a person.** "Tenant health", not "TH module". No backlog ids (MAP-013, SEC-002)
  in visible text; they belong in code comments and pull requests.
- **Verbs on buttons.** "Run checks on your tenant", "Open the map", not "Health" or "Go".
- **Say where data lives.** Any card for a private module says it runs against a tenant and publishes nothing here.
- **No people's names, tenant names or customer data** on the public site (SEC-003). Roles only.

## 5. Adding a page or a module

1. Choose its section by the job. If none fits, the module is probably two modules.
2. Explorer page: one `explorer/view-<id>.js` (docs/EXPLORER.md), then add its id to that section's `views` and a one-line `PAGES` entry in
   `design/src/charts.mjs` and run `node design/build.mjs` and `node backlog/status/sync_design.mjs`.
3. Module: add its entry to `architecture/modules.json` with `"section"` and, if it has a page on this site, `"open"`
   links (`#view` or `/path` only).
4. Worker or report page: start with `siteHeader({ section, page })` and end with `siteFooter()`.
