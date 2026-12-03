# Shared design system (AI-030)

One palette, one type scale, one chart style and one insight pattern for every page in this repo, in light and dark.
Owned by the Platform and shared core module. Other modules use it as is and propose changes through pull requests.

Reference page: `/design/dist/example.html` on the site (or `npm run local`, then http://localhost:4000/design/dist/example.html).

## The two rules

1. **Insight first.** Every finding, check, score line and report row says what we found, why it matters and what to do.
   `insight()` and `checkRow()` throw if `why` or `todo` is missing. Charts take a `takeaway`: one sentence saying what the chart shows.
2. **Tokens, never hex.** Colours come from slots (`s1`..`s8`), statuses (`good`, `warning`, `serious`, `critical`, `info`, `neutral`)
   or score bands. No page sets a colour by hand, so light and dark both work and everything matches.

## Files

| Edit | Generated (`node design/build.mjs`, never edit) | What it is |
|---|---|---|
| `src/tokens.json` | `dist/tokens.css`, `dist/tokens.json` | Colour, type, spacing, radius and motion tokens, light and dark |
| `src/components.css` | `dist/design.css` (tokens + components) | Components, all prefixed `ds-` |
| `src/charts.mjs` | `dist/charts.mjs` | Chart and component builders that return HTML strings |
| `src/ui.js` | `dist/ui.js` | Optional: tooltips, theme toggle, segmented controls |
| | `dist/design.mjs` | The CSS and ui.js as strings, plus the builders, for Worker-rendered pages |
| `src/example.html` | `dist/example.html` | The reference page |

`npm test` fails if `dist/` is stale, if a text token drops below WCAG AA contrast, if chart output contains a `style=` attribute
or a hex colour, or if the score bands drift from `health/score.mjs`.

## Using it

### A static page (served from `public/`)

```html
<link rel="stylesheet" href="/design/dist/design.css">
<script src="/design/dist/ui.js" defer></script>
<body class="ds">
  <main class="ds-page"> ... </main>
  <script type="module">
    import { insight, barList } from '/design/dist/charts.mjs';
    document.querySelector('#top').innerHTML = insight({ status: 'critical', title: '…', found: '…', why: '…', todo: '…' });
  </script>
</body>
```

Inter and JetBrains Mono are self-hosted in `vendor/fonts/` (latin subset, built by `vendor/duckdb-build`, MAP-010). Link `vendor/fonts/fonts.css`; never a font host, because the site's CSP allows `'self'` only. A page without it falls back to the system font.

### A Worker-rendered page with a nonce CSP (for example the private /health page)

```js
import { css, uiJs, scoreGauge, checkRow } from '../design/dist/design.mjs';
const html = `<style nonce="${nonce}">${css}</style> ... ${scoreGauge({ score })} ...
<script nonce="${nonce}">${uiJs}</script>`;
```

Nothing the builders return uses inline `style` attributes, so `style-src 'nonce-…'` works unchanged.

### Python reports and other tools

Read `design/dist/tokens.json`: `modes.light` and `modes.dark` hold the colours, `shared` the type and spacing.

## Builders (`charts.mjs`)

| Function | Use it for |
|---|---|
| `insight({ status, title, found, why, todo, owner, effort, evidence, tags, id })` | A finding. The core pattern. |
| `checkRow({ …same })` | A finding in a long list: one line with the why, expands to the full insight |
| `scoreGauge({ score })` | The 300 to 850 health score, coloured by band |
| `statTile({ label, value, unit, delta, deltaGood, trend, note })` | A headline number with change and sparkline |
| `barList({ title, takeaway, rows })` | Ranking: which is biggest. Wraps on phones |
| `columnChart({ title, takeaway, rows, highlight })` | Values by month or category; `highlight` mutes the rest |
| `lineChart({ title, takeaway, labels, series })` | Trends, up to 4 lines (fold the rest into "Other") |
| `segmentedBar({ title, parts })` | One whole split into parts, e.g. passed / warning / failed |
| `meter({ value, max, color })` | Coverage or progress |
| `badge(status, label)` | Status with icon and label |
| `dataTable({ columns, rows })` | Plain tables; every chart also has one behind "Show as table" |
| `siteHeader({ section, page, base, toggle })`, `siteFooter()`, `brandMark()` | The site header with the five sections, the footer and the mark, for Worker and report pages (docs/BRAND.md) |
| `SECTIONS`, `sectionOf(view)`, `BRAND` | The one list of sections and which explorer views sit in each |
| `insightNode(document, …)`, `checkRowNode`, `badgeNode` | The same as DOM nodes, for pages where `innerHTML` is not allowed |
| `legend`, `sparkline`, `fmt`, `esc` | Building blocks |

Every chart mark carries a tooltip (`data-tip` and `<title>`), every chart with two or more series has a legend, and every chart has a table view.

## Components (`design.css`)

Layout `ds-page`, `ds-stack`, `ds-row`, `ds-grid` (`--stats`, `--2`), `ds-section`. Header `ds-topbar`, `ds-brand`, `ds-nav`, `ds-hero`,
`ds-eyebrow`, `ds-title`, `ds-lede`, `ds-meta`. Surfaces `ds-card` (`--flat`, `--sunken`), `ds-callout` (`--warning`, `--critical`, `--good`).
Controls `ds-btn` (`--primary`, `--ghost`), `ds-segmented`, `ds-theme-toggle` (add `data-theme-toggle`). Data `ds-table`, `ds-badge--<status>`,
`ds-tag--<finance|hr|psa|platform>`, `ds-empty`, `ds-sr` (screen reader only).

## Colour

- **Series** `--series-1`..`8`, assigned in that fixed order and following the entity, not its rank. The order is validated for colour-vision
  deficiency in light and dark (worst adjacent ΔE 11.8 light, 10.1 dark). For scatter-style charts where every pair can touch, use only the first three.
- **Status** `--good`, `--warning`, `--serious`, `--critical` (fills) with `-ink` (text) and `-soft` (background). Reserved for state, never a series,
  and always with an icon and a label.
- **Domains** `--domain-finance`, `--domain-hr`, `--domain-psa`, `--domain-platform` for tags and identity.
- **Score bands** `--band-poor` .. `--band-exceptional`, matching `health/score.mjs`.
- **Sequential** `--seq-1`..`7` (one blue hue) for heatmaps. **Diverging** `--div-neg-3`..`--div-pos-3` with a grey midpoint.
- Text never wears a series colour. Use `--ink`, `--ink-2` or `--ink-3`.

Dark mode follows the system setting, and `data-theme="light"` or `"dark"` on `<html>` overrides it (the theme toggle sets this).

## Adding a page in a module

1. Start from `design/dist/example.html`: copy the `<head>` links and `<body class="ds">`, then open with `siteHeader({ section, page })`,
   a `ds-page`, and close with `siteFooter()`. Pick the section by the job the page serves (docs/BRAND.md).
2. Open with a `ds-hero`: an eyebrow, a title that states the finding, and a one-line lede that says what to do.
3. Lead with insights (`insight()` or `checkRow()`), then the supporting charts, each with a `takeaway`.
4. Use only `ds-` classes and tokens. If a page needs its own CSS, use `var(--…)` tokens in it, never hex.
5. Check it in light, dark and at 390px wide before opening the pull request. The reviewer checks the same.
6. In a Worker page, prefer the DOM variants (`badgeNode`, `insightNode`, `checkRowNode`). If you inline builder source into a page
   instead of importing it, note that Wrangler's esbuild runs with `keepNames`, which wraps inner functions in `__name(...)`.
   That helper exists only in the Worker bundle, so inlined builders throw in the browser unless the page defines `__name`.
   `/health` shims it and tests this in `mcp/test/health-bundle.test.js`.

## Proposing a change

The design system belongs to the Platform and shared core module. Another module that needs a new token, component or chart
opens its own small pull request that changes only `design/`, says which page needs it, and includes screenshots in light and dark.
The Platform thread reviews it. Do not fork the CSS into a module folder.

## Changing the system

Edit `design/src`, run `node design/build.mjs`, run `npm test`, and look at the example page in light, dark and at phone width.
If you change series colours, rerun a colour-vision check on the new order before merging.
