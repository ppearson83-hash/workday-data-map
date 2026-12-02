# Explorer views (MAP-013)

The explorer (`index.html`) loads the published map into DuckDB in the browser (`app.js`) and shows it in tabs.
Each tab is a **view**: one file in `explorer/` that registers itself with the core.

| File | What it holds |
| --- | --- |
| `app.js` | Loads DuckDB and the `data/*.arrow` files, then starts the views. No tab code. |
| `explorer/core.js` | Shared helpers: `q()` (query), `dataTable()`, `tableLink()`, provenance badges, `registerView()` and hash routing. |
| `explorer/views.js` | The registry: one import line per view, in nav order. |
| `explorer/view-<id>.js` | One tab each: overview, map, tables, processes, security, coverage, health, blueprint, sql. |
| `explorer/view-hubs.js` | The Overview page of the Check, Build, Move and Platform sections, built from `architecture/modules.json`. |

## Adding a view

1. Create `explorer/view-<id>.js`:

   ```js
   import { $, q, dataTable, registerView } from './core.js';

   registerView({
     id: 'example',                 // URL #example, section id v-example
     label: 'Example',              // nav button text (created if index.html has none)
     init: async () => {            // runs once, after the data has loaded
       $('#v-example').innerHTML = dataTable(await q(`select area, count(*)::int n from tbl group by 1`));
     },
     route: (arg) => {},            // runs for #example and #example/<arg>, after init
   });
   ```

2. Add `import './view-<id>.js';` to `explorer/views.js`.
3. Add its id to one section's `views` in `SECTIONS` (`design/src/charts.mjs`), then `node design/build.mjs`.
   Until it is in a section, its tab shows in every section. Sections and naming: docs/BRAND.md.
4. Add one line to `PAGES` in the same file: its tab name and what it is for. The section drop-down, Find a page
   and All pages (`explorer/nav.js`) all read it, and the tab takes its name from it.

Nothing else changes: the core creates the nav button and the `<section>` when `index.html` has none. The publish
allow-list (`pipeline/publish.json`) already covers `explorer/view-*.js`.

## Sections (BRAND-001)

The header has two rows: the five sections (Map, Check, Build, Move, Platform) and the pages of the current section.
`core.js` builds the first row from `SECTIONS` and hides second-row tabs that belong to another section. Each
section button opens the section's first view. See docs/BRAND.md.

## URLs

Every tab is `#<id>`. Detail views add an argument: `#tables/<table>`, `#processes/<bp_id>` (or `#processes/HR`),
`#security/<domain>`, `#health/<check id>`, `#coverage/<area>:<kind>`, `#map/<table>`. Reloading a URL restores
the same tab and selection. `#coverage` alone is the module-level scorecard (one row per module with its coverage
score); `#coverage/<area>` drills down to that module's tables. The Flows (`procmap.js`) and Architecture (`architecture/arch.js`) tabs route themselves.

The Operating model page (`explorer/view-opmodel.js`, `#opmodel`, `#opmodel/HR`, `#opmodel/team:<id>`) reads
`opmodel/operating_model.json` and needs no DuckDB, so it renders as soon as it is opened. See opmodel/README.md.
