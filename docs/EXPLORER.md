# Explorer views (MAP-013)

The explorer (`index.html`) loads the published map into DuckDB in the browser (`app.js`) and shows it in tabs.
Each tab is a **view**: one file in `explorer/` that registers itself with the core.

| File | What it holds |
| --- | --- |
| `app.js` | Loads DuckDB and the `data/*.arrow` files, then starts the views. No tab code. |
| `explorer/core.js` | Shared helpers: `q()` (query), `dataTable()`, `tableLink()`, provenance badges, `registerView()` and hash routing. |
| `explorer/views.js` | The registry: one import line per view, in nav order. |
| `explorer/view-<id>.js` | One tab each: overview, map, tables, processes, security, coverage, health, blueprint, sql. |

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

Nothing else changes: the core creates the nav button and the `<section>` when `index.html` has none. The publish
allow-list (`pipeline/publish.json`) already covers `explorer/view-*.js`.

## URLs

Every tab is `#<id>`. Detail views add an argument: `#tables/<table>`, `#processes/<bp_id>` (or `#processes/HR`),
`#security/<domain>`, `#health/<check id>`, `#coverage/<area>:<kind>`, `#map/<table>`. Reloading a URL restores
the same tab and selection. `#coverage` alone is the module-level scorecard (one row per module with its coverage
score); `#coverage/<area>` drills down to that module's tables. The Flows (`procmap.js`) and Architecture (`architecture/arch.js`) tabs route themselves.
