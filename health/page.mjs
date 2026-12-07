// HTML for the signed-in Tenant health page, on the shared design system (design/, AI-030). One style block (the
// design system's CSS, then the few page-only rules, which use its tokens and never a colour) and one script (the
// design system's ui.js, then the page), both under the response's CSP nonce. No style="" attributes, no innerHTML:
// data is rendered with textContent, and sizes are SVG attributes. History stays in this browser (localStorage, best
// effort). No fs, no environment, no CDN: the page is assembled once when the module loads, so a request only splices
// the nonce in (Workers: ~10 ms CPU).
//
// The design system's string builders run here, once, for what is fixed (the score gauge and the stat tiles, as
// skeletons the script fills in). Findings depend on data that arrives in the browser, so the script builds them with
// the design system's DOM builders, insightNode(), checkRowNode() and badgeNode() (createElement and textContent
// only), whose source is inlined into the script below: what we found, why it matters, what to do.
import { css, uiJs, siteHeader, siteFooter, scoreGauge, statTile, badgeNode, insightNode, checkRowNode, STATUSES, STATUS_LABEL } from '../design/dist/design.mjs';
import { simScore } from './whatif.mjs';

const PILLAR = {
  config: { label: 'Configuration', weight: 40, why: 'Configuration checks look at who can do what: security groups, approvals on business processes and tenant set-up. A failure here usually means a control is missing, so every transaction that relies on it is exposed.' },
  data: { label: 'Data', weight: 35, why: 'Data checks look at the records themselves: transactions, workers, suppliers and ledgers. A failure here means reports, pay or postings may already be wrong and need correcting.' },
  integration: { label: 'Integration', weight: 25, why: 'Integration checks look at the feeds in and out of Workday. A failure here means another system may be working from late, partial or wrong data.' },
};

// Give one element of a builder's output an id, so the script can fill it in without a query.
const withId = (html, cls, id) => html.replace(`class="${cls}"`, `id="${id}" class="${cls}"`);

// The gauge: drawn by the design system; the script moves the needle and writes the number and the band.
// Its geometry is read back from the builder (needle at 300 and at 850), so it follows the design system.
const needleAt = (score) => { const m = /class="ds-score__needle" cx="([\d.]+)" cy="([\d.]+)"/.exec(scoreGauge({ score })); return m ? [Number(m[1]), Number(m[2])] : null; };
const N0 = needleAt(300), N1 = needleAt(850);
const GEO = N0 && N1 ? { cx: (N0[0] + N1[0]) / 2, cy: N0[1], r: (N1[0] - N0[0]) / 2 } : { cx: 130, cy: 130, r: 96 };
const GAUGE = withId(withId(scoreGauge({ score: 300 }), 'ds-score__value', 'gval'), 'ds-score__band', 'gband')
  .replace('<svg ', '<svg id="gsvg" ')
  .replace('<circle class="ds-score__needle"', '<g id="gextra"></g><circle id="gneedle" visibility="hidden" class="ds-score__needle"')
  .replace(/aria-label="[^"]*"/, 'aria-label="Health score: not run yet"')
  .replace('>300</div>', '>–</div>').replace('>Poor</div>', '>Not run yet</div>');

const tile = (key, label) => withId(withId(statTile({ label, value: '–', note: '–' }), 'ds-stat__value', `sv-${key}`), 'ds-stat__note', `sn-${key}`);
const RUN_TILES = [['scored', 'Checks scored'], ['attention', 'Need attention'], ['cov', 'Coverage']].map(([k, l]) => tile(k, l)).join('\n');
const TILES = [['unc', 'Uncapped score'], ['cap', 'Cap'], ['lost', 'Points lost']].map(([k, l]) => tile(k, l)).join('\n');
const PILLAR_TILES = Object.entries(PILLAR).map(([k, p]) => withId(tile(`p-${k}`, `${p.label} · ${p.weight}% of the score`), 'ds-stat', `p-${k}`)).join('\n');

// Page-only rules. Colours, sizes and fonts come from the design system's tokens.
const PAGE_CSS = String.raw`
[hidden]{display:none!important}
.h-small{font-size:var(--fs-sm)}.h-tiny{font-size:var(--fs-xs)}.h-muted{color:var(--ink-2)}
.h-actions form{margin:0}
.h-analysis>summary{cursor:pointer;font-weight:var(--fw-semibold);color:var(--accent-ink)}
.h-analysis[open]>summary{margin-bottom:var(--space-4)}
.ds-btn:disabled{opacity:.5;cursor:default}
.h-field{font:inherit;font-size:var(--fs-sm);color:var(--ink);background:var(--surface);border:1px solid var(--line-strong);border-radius:var(--radius-md);padding:7px 10px;min-width:0}
#status{min-height:1.5em}

#frameworks .ds-table th,#frameworks .ds-table td{padding:8px 10px}

.h-wrap{overflow-wrap:anywhere}
.ds-stat__note,.ds-stat__value{overflow-wrap:anywhere}
.h-word .ds-stat__value,.ds-stat__value.h-word{font-size:var(--fs-xl);line-height:1.4}

/* run progress */
.h-steps{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:var(--space-2)}
.h-steps li{display:flex;gap:var(--space-2);align-items:center;border:1px solid var(--line);border-radius:var(--radius-md);padding:6px 10px;font-size:var(--fs-sm);background:var(--surface-2)}
.h-dot{width:18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:11px;font-weight:var(--fw-bold);background:var(--surface-sunken);color:var(--ink-2);flex:none}
.h-steps li.done .h-dot{background:var(--good-soft);color:var(--good-ink)}
.h-steps li.now{border-color:var(--accent)}.h-steps li.now .h-dot{background:var(--accent);color:var(--ink-on-accent);animation:h-pulse 1.2s ease-in-out infinite}
@keyframes h-pulse{50%{opacity:.45}}

/* severity, points */
.h-sev{display:inline-flex;align-items:center;gap:5px;font-size:var(--fs-xs);font-weight:var(--fw-semibold);color:var(--ink-2);white-space:nowrap}
.h-sev i{display:inline-flex;gap:2px}.h-sev i u{width:5px;height:11px;border-radius:2px;background:var(--surface-sunken);text-decoration:none}
.h-sev i u.on{background:var(--neutral)}.h-sev.hi{color:var(--critical-ink)}.h-sev.hi i u.on{background:var(--critical)}
.h-pts{font-variant-numeric:tabular-nums;font-weight:var(--fw-bold);font-size:var(--fs-sm);white-space:nowrap}
.h-loss{color:var(--critical-ink)}.h-gainc{color:var(--good-ink)}
.ds-insight__head .h-pts{margin-left:auto}
.h-generic{font-style:italic}

/* gauge card */
/* the gauge's 300 and 850 labels have no fill of their own in the design system, so they stay black in dark mode */
.ds-score text{fill:var(--ink-2);font-size:12px}
.ds-score__band.h-ns{margin-top:var(--space-4)}
.h-gcap{stroke:var(--ink);stroke-width:2;stroke-dasharray:3 2}
.h-gghost{fill:none;stroke:var(--ink-2);stroke-width:1.5;stroke-dasharray:3 2}
.h-bands{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;text-align:center}
.h-bands li{font-size:11px;color:var(--ink-3);line-height:1.25;padding-top:7px;position:relative}
.h-bands li i{position:absolute;top:0;left:0;right:0;height:4px;border-radius:2px;opacity:.35}
.h-bands li.on{color:var(--ink);font-weight:var(--fw-bold)}.h-bands li.on i{opacity:1}
.h-bg0{background:var(--band-poor)}.h-bg1{background:var(--band-fair)}.h-bg2{background:var(--band-good)}.h-bg3{background:var(--band-very-good)}.h-bg4{background:var(--band-exceptional)}
.h-facts{border-top:1px solid var(--line)}
.h-kv{display:flex;justify-content:space-between;gap:var(--space-3);padding:5px 0;border-bottom:1px solid var(--line);font-size:var(--fs-sm)}
.h-kv:last-child{border:0}.h-kv span:first-child{color:var(--ink-2)}.h-kv span:last-child{text-align:right;overflow-wrap:anywhere}
.h-headline{font-size:var(--fs-lg);font-weight:var(--fw-semibold);line-height:var(--lh-snug)}

/* fix first, caps, coverage */
.h-fix{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px var(--space-3);padding:var(--space-3) 0;border-top:1px solid var(--line)}
.h-fix:first-child{border-top:0;padding-top:0}
.h-n{width:28px;height:28px;border-radius:50%;background:var(--accent-soft);color:var(--accent-ink);font-weight:var(--fw-bold);display:flex;align-items:center;justify-content:center}
.h-gain{font-size:var(--fs-xl);font-weight:var(--fw-bold);color:var(--good-ink);font-variant-numeric:tabular-nums;white-space:nowrap}
.h-gain small{font-size:var(--fs-xs);font-weight:var(--fw-semibold);color:var(--ink-2);margin-left:5px}
.h-fix-head{display:flex;flex-wrap:wrap;gap:4px var(--space-3);align-items:baseline;justify-content:space-between}
.h-t{font-weight:var(--fw-semibold);overflow-wrap:anywhere}
.h-st{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:3px}
.h-together{padding-top:var(--space-3);border-top:1px solid var(--line)}
.h-capline{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.h-big{font-size:var(--fs-2xl);font-weight:var(--fw-bold);font-variant-numeric:tabular-nums}
.h-was{color:var(--ink-3);text-decoration:line-through;font-size:var(--fs-lg)}
.h-plain{margin:0;padding-left:18px;font-size:var(--fs-sm)}.h-plain li{margin:2px 0;overflow-wrap:anywhere}
.h-tick{stroke:var(--ink);stroke-width:2}
.h-dim{opacity:.4}
.h-mark{fill:var(--ink);stroke:var(--surface);stroke-width:2}
.h-ends{display:flex;justify-content:space-between;font-size:var(--fs-xs);color:var(--ink-3);font-variant-numeric:tabular-nums}
.h-px{display:flex;flex-direction:column;gap:var(--space-2);margin-top:var(--space-2)}

/* trend, what moved */
.h-trend svg{display:block;width:100%;height:auto;overflow:visible}
.h-tband{opacity:.14}
.t-rest{fill:var(--surface);stroke:var(--series-1);stroke-width:2}
.t-null{fill:var(--surface);stroke:var(--ink-3);stroke-width:1.5;stroke-dasharray:2 2}
.h-mv{display:grid;grid-template-columns:minmax(0,1fr) minmax(90px,150px) 52px;gap:4px var(--space-3);align-items:center;padding:9px 0;border-top:1px solid var(--line)}
.h-mv-name{min-width:0}
.h-mv svg{display:block;overflow:visible}
.h-up{fill:var(--div-neg-2)}.h-down{fill:var(--div-pos-2)}
.h-mv-val{text-align:right}
@media (max-width:520px){.h-mv{grid-template-columns:minmax(0,1fr) 52px}.h-mv-name{grid-column:1/-1}}

/* all checks */
.h-toolbar{display:flex;flex-wrap:wrap;gap:var(--space-2);align-items:center}
.h-toolbar input[type=search]{flex:1 1 180px}
.h-chips{display:flex;flex-wrap:wrap;gap:6px}
.h-chip{font:inherit;display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line);border-radius:var(--radius-pill);padding:2px 10px 2px 2px;background:var(--surface);color:var(--ink);cursor:pointer}
.h-chip[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-soft)}
.h-chip .h-c{font-size:var(--fs-sm);font-variant-numeric:tabular-nums;color:var(--ink-2);font-weight:var(--fw-medium)}
.h-grp{display:flex;flex-direction:column;gap:var(--space-2);margin-top:var(--space-3)}
.h-grp-h{display:flex;flex-wrap:wrap;gap:4px var(--space-3);align-items:baseline;justify-content:space-between;padding-bottom:6px;border-bottom:2px solid var(--line)}
.h-sub-h{display:flex;flex-wrap:wrap;gap:var(--space-2);align-items:center;margin-top:var(--space-1)}
.ds-check__why{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.ds-check[open] .ds-check__why{display:none}
.ds-check__title .ds-insight__id{margin-left:var(--space-2);font-weight:var(--fw-regular)}
.h-side{display:contents}
.h-m{font-size:var(--fs-sm);font-variant-numeric:tabular-nums;color:var(--ink-2);white-space:nowrap}
@media (max-width:640px){.ds-check>summary{grid-template-columns:minmax(0,1fr)}.ds-check__side{flex-wrap:wrap}.ds-check__chev{margin-left:auto}}
.h-dgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--space-4) var(--space-6);padding-top:var(--space-4);border-top:1px dashed var(--line)}
@media (max-width:640px){.h-dgrid{grid-template-columns:minmax(0,1fr)}}
.h-dgrid>div{min-width:0;overflow-wrap:anywhere;display:flex;flex-direction:column;gap:6px}.h-dgrid .h-wide{grid-column:1/-1}
.h-dgrid p{font-size:var(--fs-md)}
.h-tags{display:flex;flex-wrap:wrap;gap:6px}
@media print{.h-actions,.h-toolbar,#runcard{display:none}}

/* score factors (the credit-report panel) */
.h-fac{padding:var(--space-3) 0;border-top:1px solid var(--line);display:flex;flex-direction:column;gap:7px}
.h-fac:first-child{border-top:0;padding-top:0}
.h-fac-h{display:flex;flex-wrap:wrap;gap:4px var(--space-3);align-items:baseline;justify-content:space-between}
.h-fac-n{display:flex;flex-wrap:wrap;gap:6px var(--space-2);align-items:center;min-width:0}
.h-fac-name{font-weight:var(--fw-semibold);overflow-wrap:anywhere}
.h-grade{display:inline-flex;align-items:center;gap:6px;font-size:var(--fs-xs);font-weight:var(--fw-semibold);color:var(--ink-2);border:1px solid var(--line);border-radius:var(--radius-pill);padding:2px 9px;white-space:nowrap}
.h-grade i{width:8px;height:8px;border-radius:50%;flex:none}
.h-gb0{background:var(--band-poor)}.h-gb1{background:var(--band-fair)}.h-gb2{background:var(--band-good)}.h-gb3{background:var(--band-very-good)}.h-gb4{background:var(--band-exceptional)}
.h-fac-foot{display:flex;flex-wrap:wrap;gap:4px var(--space-3);align-items:baseline;font-size:var(--fs-sm);color:var(--ink-2)}
.h-link{font:inherit;font-size:var(--fs-sm);color:var(--accent-ink);background:none;border:0;padding:0;cursor:pointer;text-decoration:underline;text-align:left}

/* what-if simulator */
.h-out{display:flex;flex-wrap:wrap;gap:var(--space-2) var(--space-5);align-items:baseline;padding:var(--space-3);border:1px solid var(--line);border-radius:var(--radius-lg);background:var(--surface-2)}
.h-out .h-big{line-height:1.1}
.h-simrow{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:2px var(--space-3);align-items:start;padding:9px 0;border-top:1px solid var(--line)}
.h-simrow:first-child{border-top:0}
.h-simrow input[type=checkbox]{width:18px;height:18px;margin:1px 0;accent-color:var(--accent);flex:none}
.h-simrow label{font-weight:var(--fw-semibold);overflow-wrap:anywhere;cursor:pointer}
.h-simrow .h-st{grid-column:2}
.h-sum{padding-top:var(--space-3);border-top:1px solid var(--line)}

/* progress: streaks, milestones, badges */
.h-streak{display:flex;flex-wrap:wrap;gap:var(--space-3) var(--space-5);align-items:baseline}
.h-badges{display:flex;flex-wrap:wrap;gap:var(--space-2)}
.h-badge{display:flex;gap:var(--space-2);align-items:center;border:1px solid var(--line);border-radius:var(--radius-md);padding:8px 10px;background:var(--surface-2);flex:1 1 210px;min-width:0}
.h-badge.off{opacity:.55}
.h-badge div{min-width:0}
.h-badge b{display:block;font-size:var(--fs-sm);overflow-wrap:anywhere}
.h-badge em{display:block;font-size:var(--fs-xs);color:var(--ink-2);font-style:normal;overflow-wrap:anywhere}
.h-medal{width:28px;height:28px;border-radius:50%;background:var(--surface-sunken);color:var(--ink-3);display:flex;align-items:center;justify-content:center;font-weight:var(--fw-bold);flex:none}
.h-badge.on .h-medal{background:var(--accent-soft);color:var(--accent-ink)}
.h-badge.new{border-color:var(--accent);animation:h-pop 1.4s ease-out 1}
@keyframes h-pop{0%{transform:scale(.97)}35%{transform:scale(1.025)}100%{transform:scale(1)}}
@media (prefers-reduced-motion:reduce){.h-badge.new{animation:none}.h-steps li.now .h-dot{animation:none}}
.h-imp{display:flex;flex-wrap:wrap;gap:var(--space-2);align-items:center;padding-top:var(--space-3);border-top:1px solid var(--line)}
.h-imp input[type=file]{font-size:var(--fs-xs);max-width:100%}
`;

const BODY = String.raw`
<body class="ds">${siteHeader({ section: 'check', page: 'Tenant health', toggle: false })}<main class="ds-page">
<header class="ds-hero">
 <div class="ds-row ds-row--between">
  <div class="ds-stack ds-stack--tight"><span class="ds-eyebrow">Check · Private · read-only</span><h1 class="ds-title">Tenant health</h1><p class="ds-lede">See what needs attention, why it matters and what to fix first.</p><p class="ds-meta">Checks use your Workday access. Snapshots stay in this browser.</p></div>
  <div class="ds-row h-actions"><button id="run" class="ds-btn ds-btn--primary">Run checks</button><button id="dl" class="ds-btn" disabled>Download snapshot JSON</button><button id="clear" class="ds-btn">Clear history</button>
  <button class="ds-theme-toggle" data-theme-toggle aria-label="Colour theme">Theme: system</button>
  <form method="post" action="/health/signout"><button type="submit" class="ds-btn ds-btn--ghost">Sign out</button></form></div>
 </div>
 <div id="status" class="h-muted" role="status" aria-live="polite"></div>
</header>

<section class="ds-card" id="runcard" hidden aria-label="Run progress">
 <span class="ds-eyebrow">Reading your tenant</span>
 <h2 id="runtitle">Starting</h2>
 <div id="pbar" role="progressbar" aria-label="Checks done" aria-valuemin="0" aria-valuemax="1" aria-valuenow="0"></div>
 <div class="ds-meta" id="runsub"></div>
 <ol class="h-steps" id="steps"></ol>
 <div class="ds-row" id="tally"></div>
</section>

<section class="ds-card" id="intro">
 <h2>Ready for your first results</h2>
 <p class="ds-card__sub" id="introhist"></p>
 <p>After a run you can review your score, open the highest-priority findings and filter the individual checks.</p>
 <a href="/#check">Explore an example report</a>
</section>

<div id="results" class="ds-stack ds-stack--loose" hidden>
<section class="ds-stack" aria-labelledby="glanceh">
 <h2 id="glanceh">Tenant health at a glance</h2>
 <div class="ds-health-overview">
  <div class="ds-card" id="gaugecard">
   <h3 class="ds-card__title">Health score</h3><div id="gauge">__GAUGE__</div>
   <p class="ds-card__sub" id="headline"></p>
   <details class="ds-reference"><summary>Understand this score</summary>
    <ul class="h-bands" id="bands"></ul><div id="nextband" class="ds-stack ds-stack--tight"></div>
    <p class="ds-card__sub" id="gaugenote"></p><div id="facts" class="h-facts"></div><p class="ds-meta" id="disclaimer"></p>
   </details>
  </div>
  <div class="ds-stack"><div class="ds-health-stats">__RUN_TILES__</div>
   <div class="ds-card"><h3 class="ds-card__title">Check results</h3><div id="runmix"></div></div>
  </div>
 </div>
</section>

<section class="ds-stack" id="riskcard" aria-labelledby="riskh">
 <div class="ds-section__head"><h2 id="riskh">Fix these first</h2><p>Ranked by points lost in this run.</p></div>
 <div id="risks" class="ds-stack"></div>
</section>

<section class="ds-card" id="checkscard">
 <h2>All checks</h2>
 <p class="ds-card__sub">Grouped by pillar and severity. Each line says why the check matters; open it for what we found, what to do and the result against the thresholds.</p>
 <div class="h-toolbar">
  <input type="search" class="h-field" id="fq" placeholder="Search checks" aria-label="Search checks">
  <select class="h-field" id="fpillar" aria-label="Pillar"><option value="">All pillars</option><option value="config">Configuration</option><option value="data">Data</option><option value="integration">Integration</option></select>
  <select class="h-field" id="fgroup" aria-label="Group by"><option value="pillar">Group: pillar and severity</option><option value="status">Group: status</option><option value="none">No grouping</option></select>
  <select class="h-field" id="fsort" aria-label="Sort by"><option value="impact">Sort: points lost</option><option value="severity">Sort: severity</option><option value="status">Sort: status</option><option value="id">Sort: check id</option></select>
  <button id="expand" class="ds-btn">Expand all</button>
 </div>
 <div class="h-chips" id="fstatus" role="group" aria-label="Filter by status"></div>
 <div class="ds-meta" id="fcount" role="status"></div>
 <div id="rows"></div>
 <p class="ds-meta" id="checksnote">Error and skipped checks are not scored; they lower coverage, and a severity-5 check that was not tested caps the score at 669. Evidence is kept as hashed ids only.</p>
</section>
<details class="ds-card h-analysis"><summary>Score breakdown, trends and planning tools</summary>
<div class="ds-stack">
<section class="ds-grid ds-grid--stats" aria-label="Score in numbers">__TILES__</section>
<section class="ds-card" id="faccard">
 <span class="ds-eyebrow">What moves the score</span>
 <h2>Score factors</h2>
 <p class="ds-card__sub">The checks in six groups, read like the factors on a credit report: a grade, how far the group can move the score, the points it is losing today, and which way it went since the last run.</p>
 <div id="faclist"></div>
 <p class="ds-meta" id="facnote"></p>
</section>

<section class="ds-grid ds-grid--2">
 <div class="ds-card" id="simcard">
  <span class="ds-eyebrow">What if</span>
  <h2>Try a fix</h2>
  <p class="ds-card__sub">Tick what you could put right and watch the score, the band and the cap move. The same arithmetic as the server, run in this browser on today's results.</p>
  <div class="h-out" id="simout"></div>
  <div id="simband"></div>
  <div class="ds-row"><button id="simtop" class="ds-btn">Tick the top three</button><button id="simclear" class="ds-btn ds-btn--ghost">Clear</button></div>
  <div id="simrows"></div>
  <p class="ds-meta" id="simnote"></p>
 </div>
 <div class="ds-card" id="nbfcard">
  <span class="ds-eyebrow">Best value first</span>
  <h2>Next best fix</h2>
  <p class="ds-card__sub">Ranked by points for the work: what a fix recovers against a rough size for the job. The sizes are estimates from the failing records, not quotes.</p>
  <div id="nbf" class="ds-stack ds-stack--tight"></div>
 </div>
</section>

<section class="ds-card" id="gamecard">
 <span class="ds-eyebrow">Your progress</span>
 <h2>Streaks, milestones and badges</h2>
 <p class="ds-card__sub">Worked out from the snapshots this browser holds. Nothing here leaves the browser, and clearing the history clears it.</p>
 <div class="h-streak" id="streak"></div>
 <div id="milestones" class="ds-stack ds-stack--tight"></div>
 <div class="h-badges" id="badges"></div>
</section>

<section class="ds-grid ds-grid--2">
 <div class="ds-card"><h2>Fix first</h2><p class="ds-card__sub">The three actions worth the most points on the next run.</p><div id="fixes"></div></div>
 <div class="ds-stack">
  <div class="ds-card"><h2>Caps, in plain words</h2><div id="capx" class="ds-stack ds-stack--tight"></div></div>
  <div class="ds-card"><h2>Coverage, in plain words</h2><div id="covx" class="ds-stack ds-stack--tight"></div></div>
 </div>
</section>

<section class="ds-grid" id="pillars" aria-label="Sub-scores by pillar">
__PILLARS__
</section>

<section class="ds-grid ds-grid--2">
 <div class="ds-card" id="ntcard"><h2>What was not tested</h2><p class="ds-card__sub">A check that did not run is not a pass. These checks are outside the score.</p><div id="nottested" class="ds-stack ds-stack--tight"></div></div>
 <div class="ds-card" id="fwcard"><h2>By framework</h2><p class="ds-card__sub">How the checks a pack can run came out in this run, by the framework they give evidence for.</p><div id="frameworks" class="ds-stack ds-stack--tight"></div></div>
</section>

<section class="ds-grid ds-grid--2">
 <div class="ds-card"><h2>Trend</h2><p class="ds-card__sub">Score of each snapshot kept in this browser, scored under today's catalogue.</p>
  <p class="h-small" id="trendsum"></p>
  <div class="h-trend" id="trend"></div><ul class="ds-legend" id="trendkey"></ul><div id="trendtable"></div>
  <div class="h-imp"><label class="h-small" for="imp">Add runs from a snapshot file</label><input type="file" id="imp" accept="application/json,.json" disabled><span class="ds-meta" id="impnote"></span></div></div>
 <div class="ds-card" id="movedcard"><h2>What moved since the last run</h2><p class="ds-card__sub" id="movedlede"></p><div id="moved" class="ds-stack ds-stack--tight"></div></div>
</section>
</div></details>
</div>
<footer class="ds-footer">Scores run from 300 to 850. Poor 300 to 579, Fair 580 to 669, Good 670 to 739, Very good 740 to 799, Exceptional 800 to 850. Nothing on this page is stored on the server. The score is a diagnostic of the checks that ran. It is not an audit opinion.</footer>
</main>${siteFooter({ local: true })}`.replace('__GAUGE__', () => GAUGE).replace('__RUN_TILES__', () => RUN_TILES).replace('__TILES__', () => TILES).replace('__PILLARS__', () => PILLAR_TILES);

// The DOM builders go into the page script as source (Function.prototype.toString), in their own scope. They lean on
// three small private helpers in design/dist/charts.mjs; these are copies of them, word for word, and
// mcp/test/health.test.js fails if they drift. Wrangler bundles with esbuild's keepNames, which wraps inner arrow
// functions as __name(fn, "name"), so the scope defines a pass-through __name. If a bundler ever renamed the builders
// or their helpers (a name clash gives STATUSES2 and the like), the guard below stops the module loading rather than
// shipping a page script that cannot run. mcp/test/health-bundle.test.js bundles this module the way Wrangler does
// and runs the builders from the page script: that is the real check.
const DS_HELPERS = String.raw`const safeHref = (h) => /^(https?:\/\/|\/(?!\/)|\.{0,2}\/|#|\?)/i.test(String(h).trim()) || !/^[a-z][a-z0-9+.-]*:/i.test(String(h).trim());
const el = (doc, tag, cls, text) => {
  const n = doc.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
};
const proseNode = (doc, v) => {
  if (!Array.isArray(v)) return el(doc, 'p', '', v);
  const ul = el(doc, 'ul');
  for (const x of v) ul.appendChild(el(doc, 'li', '', x));
  return ul;
};`;
const DS_FNS = { badgeNode, insightNode, checkRowNode };
for (const [name, fn] of Object.entries(DS_FNS)) {
  const src = String(fn);
  if (!src.startsWith(`function ${name}(doc, `) || /\b(badgeNode|insightNode|checkRowNode|el|proseNode|safeHref|STATUSES|STATUS_LABEL)\d/.test(src))
    throw new Error(`health/page: design system ${name}() cannot be inlined as source (renamed by a bundler?)`);
}
const DS_NODES = `var dsn = (function () {
var __name = function (f) { return f; };
const STATUSES = ${JSON.stringify(STATUSES)}, STATUS_LABEL = ${JSON.stringify(STATUS_LABEL)};
${DS_HELPERS}
${Object.values(DS_FNS).map(String).join('\n')}
return { badgeNode: badgeNode, insightNode: insightNode, checkRowNode: checkRowNode };
})();`;

// health/whatif.mjs simScore() goes into the page script as source too (same bundler guard as the builders above):
// it is one self-contained function with no outside names, so the browser can re-score a what-if without a request.
const SIM_FN = String(simScore);
if (!SIM_FN.startsWith('function simScore(cfg, checks, statuses, prior)') || /\bsimScore\d/.test(SIM_FN))
  throw new Error('health/page: whatif simScore() cannot be inlined as source (renamed by a bundler?)');
const SIM_SRC = `var SIMFN = (function () {
var __name = function (f) { return f; };
${SIM_FN}
return simScore;
})();`;

const SCRIPT = String.raw`
(function () {
  'use strict';
  var KEY = 'wdmap-health-history', MAX = 36, last = null; // health/history.mjs HISTORY_MAX (the server refuses more); a test holds the two together
  var SVGNS = 'http://www.w3.org/2000/svg';
  var view = { q: '', pillar: '', group: 'pillar', sort: 'impact', status: {}, open: {}, all: false };
  var BANDS = [[300, 580, 'Poor', 'poor'], [580, 670, 'Fair', 'fair'], [670, 740, 'Good', 'good'], [740, 800, 'Very good', 'very-good'], [800, 850, 'Exceptional', 'exceptional']];
  var PILLARS = ['config', 'data', 'integration'];
  var PILLAR = __PILLAR__, GEO = __GEO__;
  // The server's scoring arithmetic (health/whatif.mjs simScore), inlined so the what-if simulator costs no request.
  __SIM__
  // The six factors, read like the factors on a credit report. A check belongs to one by its catalogue impact area.
  var FACTORS = [
    { key: 'access', label: 'Access control', areas: ['Security'], what: 'Who can sign in, what they can reach, and whether leavers lose access the same day.' },
    { key: 'financial', label: 'Financial controls', areas: ['Financial accuracy'], what: 'Journals, suppliers and payments: the controls the reported numbers rest on.' },
    { key: 'payroll', label: 'Payroll accuracy', areas: ['Payroll accuracy'], what: 'Pay results, costing and the inputs that drive them.' },
    { key: 'quality', label: 'Data quality', areas: ['Data quality'], what: 'Whether the records themselves are complete, current and consistent.' },
    { key: 'integration', label: 'Integration reliability', areas: ['Operational resilience'], what: 'Feeds in and out of Workday finishing on time and in full.' },
    { key: 'compliance', label: 'Compliance', areas: ['Compliance', 'Employee experience'], what: 'The evidence an auditor or a regulator asks to see.' },
    { key: 'other', label: 'Other checks', areas: [], what: 'Checks whose impact area is not set in the catalogue.' }
  ];
  var PKEY = 'wdmap-health-progress';
  // CONN-003: the same page serves a connection's tenant at /t/<id>/health; its calls and its browser history stay
  // under that prefix, so snapshots of different tenants never mix.
  var HB = ((typeof location !== 'undefined' && location.pathname || '').match(/^\/t\/c_[a-f0-9]{12}(?=\/health)/) || [''])[0];
  KEY += HB; PKEY += HB;
  // The design system's DOM builders: badgeNode, insightNode, checkRowNode.
  __DSNODES__
  // The page's five statuses on the design system's status colours. Error and skipped are "not scored": neutral.
  var DS = { red: 'critical', amber: 'warning', green: 'good', error: 'neutral', skipped: 'neutral' };
  var SEV = { 5: 'Critical', 4: 'High', 3: 'Medium', 2: 'Low', 1: 'Minor' };
  var SEV_WHY = {
    5: 'It is a severity 5 check: the kind of failure an auditor reports. While it is red the whole score is capped.',
    4: 'It is a severity 4 check: a failure is likely to cause a finding or a material error if left open.',
    3: 'It is a severity 3 check: a failure causes rework and weakens a control, but is rarely material on its own.',
    2: 'It is a severity 2 check: good housekeeping that keeps small problems from growing.',
    1: 'It is a severity 1 check: a hygiene item with little direct risk.'
  };
  var STATUS = {
    red: { label: 'Red', means: 'Outside the amber threshold. Earns no credit.' },
    amber: { label: 'Amber', means: 'Between the green and amber thresholds. Earns half credit.' },
    green: { label: 'Green', means: 'Within the green threshold. Earns full credit.' },
    error: { label: 'Error', means: 'The check could not be read, so it is not scored and lowers coverage. It is never counted as a red.' },
    skipped: { label: 'Skipped', means: 'The check did not run, so it is not scored and lowers coverage.' }
  };
  var ORDER = ['red', 'amber', 'error', 'skipped', 'green'];
  var REASON = {
    RefusedTool: 'the check asked for a tool outside the read-only allow-list',
    SignInExpired: 'the Workday sign-in expired during the run',
    DeadlineExceeded: 'the batch ran out of time',
    CallBudgetExceeded: 'the check needed more Workday calls than one request allows',
    ToolError: 'Workday refused or failed the read (often a missing scope or permission)',
    UnknownTotal: 'Workday did not say how many rows there are',
    JoinTruncated: 'the joined data was too large to match in full',
    PopulationTruncated: 'there were more rows than the check reads, so it could not be tested in full',
    ValueError: 'the check definition is not valid',
    Exception: 'an unexpected error'
  };


  var $ = function (id) { return document.getElementById(id); };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = String(text); return e; }
  function add(parent) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]); return parent; }
  function sv(tag, attrs, text) { var e = document.createElementNS(SVGNS, tag); Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); }); if (text !== undefined) e.textContent = String(text); return e; }
  function loadHist() { try { var h = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(h) ? h.filter(function (x) { return x && typeof x === 'object' && x.results && typeof x.results === 'object'; }).slice(-MAX) : []; } catch (e) { return []; } }
  function saveHist(h) { try { localStorage.setItem(KEY, JSON.stringify(h.slice(-MAX))); } catch (e) { /* private window or blocked storage: history just is not kept */ } }
  // What goes to /health/score: statuses, a result's error class name (the reason it was not tested, this run only)
  // and each snapshot's versions and parameter set, so runs under different parameter sets are not compared.
  function statusOnly(s, withDetail) {
    var r = {}; Object.keys(s.results || {}).forEach(function (k) {
      var x = s.results[k]; r[k] = { status: x.status };
      if (withDetail && typeof x.detail === 'string' && /^[A-Za-z][A-Za-z0-9]{0,39}$/.test(x.detail)) r[k].detail = x.detail;
    });
    var o = { run_id: s.run_id, extracted_at: s.extracted_at, results: r };
    if (s.catalogue_version) o.catalogue_version = s.catalogue_version;
    if (s.scoring_version) o.scoring_version = s.scoring_version;
    if (s.parameter_set) o.parameter_set = s.parameter_set;
    return o;
  }
  function setStatus(t) { $('status').textContent = t; }
  function pct(x) { return x === null || x === undefined ? 'n/a' : Math.round(x * 100) + '%'; }
  function pts(x) { var a = Math.abs(x); return a >= 10 || a === Math.round(a) ? String(Math.round(a)) : a.toFixed(1); }
  function signed(x) { return (x > 0 ? '+' : x < 0 ? '−' : '') + pts(x); }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : (many || one + 's')); }
  function when(iso) { return iso ? String(iso).replace('T', ' ').slice(0, 16) + ' UTC' : 'unknown time'; }
  function bandOf(v) { for (var i = BANDS.length - 1; i >= 0; i--) if (v >= BANDS[i][0]) return i; return 0; }
  /* ---------- design system pieces, built in the browser ---------- */
  // badgeNode(): the page's status (Red, Amber, ...) on the design system's status colour, with an optional count.
  function label(s) { return (STATUS[s] || { label: s }).label; }
  function badge(s, n) { return dsn.badgeNode(document, DS[s] || 'neutral', label(s) + (n === undefined ? '' : ' ' + n)); }
  function before(parent, ref) { for (var i = 2; i < arguments.length; i++) if (arguments[i]) parent.insertBefore(arguments[i], ref); return parent; }
  function tag(t) { return el('span', 'ds-tag ds-tag--plain', t); }
  function callout(kind, text) { return add(el('div', 'ds-callout' + (kind ? ' ds-callout--' + kind : '')), el('p', null, text)); }
  function lab(text) { return el('span', 'ds-insight__label', text); }
  function tip(node, text) { node.setAttribute('data-tip', text); node.appendChild(sv('title', null, text)); return node; }
  // insightNode(): status, title, what we found, why it matters, what to do. It throws without a why or a to-do, so
  // a check with no catalogue why gets general guidance (whyOf), labelled as such. The page adds severity, pillar
  // and points to the head, and the page's own status words to the badge.
  function insightCard(o) {
    var a = dsn.insightNode(document, { status: DS[o.status] || 'neutral', id: o.id, title: o.title, found: o.found, why: o.why.text, todo: o.todo, headingLevel: o.h === 'h4' ? 4 : 3 });
    var h = a.children[0], why = a.children[1].children[1];
    h.children[0].textContent = label(o.status);
    before(h, h.children[1], o.sev ? sevChip(o.sev) : null, o.pillar ? tag(o.pillar) : null);
    if (o.pts) before(h, h.children[h.children.length - 1], el('span', 'h-pts h-loss', o.pts));
    if (o.why.generic) { why.children[0].textContent = 'Why it matters (general guidance)'; why.children[1].className = 'h-generic'; }
    return a;
  }
  function legendItem(cls, text, shape) {
    var li = el('li'), g = sv('svg', { viewBox: '0 0 12 12', 'aria-hidden': 'true' });
    g.appendChild(shape === 'dot' ? sv('circle', { 'class': cls, cx: 6, cy: 6, r: 4.5 }) : shape === 'diamond' ? sv('rect', { 'class': cls, x: 2.5, y: 2.5, width: 7, height: 7, transform: 'rotate(45 6 6)' }) : sv('rect', { 'class': cls, x: 1, y: 1, width: 10, height: 10, rx: 2 }));
    add(li, g); li.appendChild(document.createTextNode(text)); return li;
  }
  function svgBox(cls, h, label) { return sv('svg', { 'class': 'ds-svg ' + cls, width: '100%', height: h, role: 'img', 'aria-label': label }); }
  // A marker at x% that keeps its pixel width (nested svg, as the design system's charts do).
  function at(xPct, node) { var g = sv('svg', { x: xPct.toFixed(2) + '%', y: 0, overflow: 'visible' }); g.appendChild(node); return g; }
  // meter(): a track and a fill; tickPct adds a mark with a label above it.
  function meterBar(value, colour, label, tickPct, tickText) {
    var top = tickPct === undefined ? 0 : 16, g = svgBox('ds-meter', top + 8, label), p = Math.max(0, Math.min(100, value));
    g.appendChild(sv('rect', { 'class': 'ds-track', x: 0, y: top, width: '100%', height: 8, rx: 4 }));
    if (p > 0) g.appendChild(sv('rect', { 'class': 'ds-s' + colour, x: 0, y: top, width: p.toFixed(2) + '%', height: 8, rx: 4 }));
    if (tickPct !== undefined) { g.appendChild(at(tickPct, sv('line', { 'class': 'h-tick', x1: 0, x2: 0, y1: top - 3, y2: top + 11 }))); g.appendChild(sv('text', { x: tickPct + '%', y: 10, 'text-anchor': 'middle' }, tickText)); }
    return g;
  }
  function table(heads, numCol, rows) {
    var tb = el('table', 'ds-table'), th = el('thead'), hr = el('tr'), body = el('tbody');
    heads.forEach(function (h, i) { var c = el('th', numCol(i) ? 'ds-num' : null, h); c.setAttribute('scope', 'col'); hr.appendChild(c); });
    rows.forEach(function (r) { var tr = el('tr'); r.forEach(function (v, i) { tr.appendChild(el('td', numCol(i) ? 'ds-num' : null, v)); }); body.appendChild(tr); });
    add(th, hr); add(tb, th, body); return add(el('div', 'ds-table-wrap'), tb);
  }
  function sevChip(n) {
    var s = el('span', 'h-sev' + (n >= 4 ? ' hi' : '')), bars = el('i');
    bars.setAttribute('aria-hidden', 'true');
    for (var i = 1; i <= 5; i++) bars.appendChild(el('u', i <= n ? 'on' : null));
    add(s, bars); s.appendChild(document.createTextNode('Sev ' + n + (SEV[n] ? ' · ' + SEV[n] : ''))); return s;
  }
  // Catalogue text can be a string, a list or a small object: always shown as plain text.
  function txt(v) {
    if (v === null || v === undefined) return '';
    if (typeof v === 'string') return v.trim();
    if (typeof v === 'number' || typeof v === 'boolean') return String(v);
    if (Array.isArray(v)) return v.map(txt).filter(Boolean).join(', ');
    if (typeof v === 'object') {
      var head = txt(v.title || v.name || v.label || v.text || v.ref || '');
      var rest = Object.keys(v).filter(function (k) { return ['title', 'name', 'label', 'text', 'ref'].indexOf(k) < 0; }).map(function (k) { var t = txt(v[k]); return t ? (head && k === 'url' ? t : k.replace(/_/g, ' ') + ': ' + t) : ''; }).filter(Boolean);
      return [head].concat(rest).filter(Boolean).join(' · ');
    }
    return '';
  }
  function list(v) { return Array.isArray(v) ? v.map(txt).filter(Boolean) : (txt(v) ? [txt(v)] : []); }
  function chk(data, id) { return data.checks[id] || {}; }
  function title(data, id) { var r = data.snapshot.results[id]; return (r && r.title) || chk(data, id).title || id; }
  // Every result gets a reason to care: the catalogue's own words when it has them, otherwise general guidance
  // from the pillar and the severity (marked as general).
  function whyOf(c) {
    var w = txt(c.why_it_matters) || txt(c.business_risk);
    if (w) return { text: w, generic: false };
    var p = PILLAR[c.pillar];
    return { text: [(p && p.why) || '', SEV_WHY[c.severity] || ''].filter(Boolean).join(' ') || 'This check is part of the scored catalogue.', generic: true };
  }
  function nextOf(c) { return txt(c.next_step) || txt(c.fix_hint) || 'Open the check below, look at the failing records in Workday, and agree an owner for the fix.'; }
  function block(label, text, cls) { if (!text) return null; return add(el('div', cls || null), lab(label), el('p', null, text)); }
  function fmtMetric(r, rule) {
    if (r.metric === null || r.metric === undefined) return '';
    if (rule && rule.metric === 'rate') return (Math.round(r.metric * 1000) / 10) + '%';
    return String(r.metric);
  }
  function fmtThreshold(v, rule) { return v === null || v === undefined ? '?' : rule.metric === 'rate' ? (Math.round(v * 1000) / 10) + '%' : String(v); }
  // What we found, in words: the status and what it earns, the reason a check has no result, and the measurement.
  function foundOf(data, id) {
    var r = data.snapshot.results[id] || {}, rule = chk(data, id).rule, m = STATUS[r.status] || { label: r.status, means: '' }, out = m.label + ': ' + m.means;
    if (r.detail) out += ' Reason: ' + (REASON[r.detail] || r.detail) + ' (' + r.detail + ').';
    if (r.metric !== null && r.metric !== undefined) {
      var what = rule && rule.metric === 'rate' ? fmtMetric(r, rule) + ' of the population fails' : plural(r.failing === null || r.failing === undefined ? r.metric : r.failing, 'failing record');
      out += ' Measured: ' + what + (r.population != null && r.failing != null ? ' (' + r.failing + ' of ' + r.population + ').' : '.');
    }
    return out;
  }

  /* ---------- gauge: design system scoreGauge(), drawn on the server; here the needle, the number and the cap ---------- */
  function gpt(v, r) { var a = Math.PI * (1 - (Math.max(300, Math.min(850, v)) - 300) / 550); return [(GEO.cx + r * Math.cos(a)).toFixed(2), (GEO.cy - r * Math.sin(a)).toFixed(2)]; }
  function underSixty(s) { return Math.min(59, Math.floor(s.coverage * 100)) + '%'; }
  function renderGauge(s) {
    var scored = s.score !== null, bi = scored ? bandOf(s.score) : -1, needle = $('gneedle'), extra = $('gextra');
    $('gsvg').setAttribute('aria-label', scored ? 'Health score ' + s.score + ' out of 850, band ' + s.band + (s.cap ? ', capped at ' + s.cap : '') : 'Not scored: coverage ' + pct(s.coverage) + ' is under 60%');
    extra.replaceChildren();
    if (s.cap) { var c0 = gpt(s.cap, GEO.r - 12), c1 = gpt(s.cap, GEO.r + 12); extra.appendChild(tip(sv('line', { 'class': 'h-gcap', x1: c0[0], y1: c0[1], x2: c1[0], y2: c1[1] }), 'Cap: ' + s.cap)); }
    if (scored) { // a run that is not scored shows its coverage, never a number or a pointer
      if (s.cap && s.uncapped > s.score) { var u = gpt(s.uncapped, GEO.r); extra.appendChild(tip(sv('circle', { 'class': 'h-gghost', cx: u[0], cy: u[1], r: 8 }), 'Uncapped score: ' + s.uncapped)); }
      var p = gpt(s.score, GEO.r); needle.setAttribute('cx', p[0]); needle.setAttribute('cy', p[1]);
    }
    needle.setAttribute('visibility', scored ? 'visible' : 'hidden');
    $('gval').textContent = scored ? String(s.score) : underSixty(s);
    $('gband').textContent = scored ? s.band : 'coverage · not scored';
    $('gband').className = 'ds-score__band' + (scored ? '' : ' h-ns'); // the longer line sits under the 300 and 850 labels
    var bl = $('bands'); bl.replaceChildren();
    BANDS.forEach(function (b, i) {
      var li = el('li', scored && i === bi ? 'on' : null); add(li, el('i', 'h-bg' + i));
      li.appendChild(document.createTextNode(b[2])); add(li, el('div', null, b[0] + '–' + (i === 4 ? 850 : b[1] - 1)));
      if (scored && i === bi) li.setAttribute('aria-current', 'true');
      bl.appendChild(li);
    });
    $('gaugenote').textContent = !scored ? 'Coverage is ' + underSixty(s) + ' of the runnable checks, by weight. A score needs 60%, so no number is shown.'
      : s.cap && s.uncapped > s.score ? 'Dashed mark: the cap at ' + s.cap + '. Dashed ring: the uncapped score, ' + s.uncapped + '.' : '';
    $('gaugenote').hidden = !$('gaugenote').textContent;
  }

  /* ---------- insights ---------- */
  function capFor(n) { return n >= 3 ? 579 : n >= 1 ? 669 : 850; }
  // The severity-5 checks that were not tested, which cap the score at 669 whatever the reds do.
  function untested(s) { return s.not_tested_cap_by || []; }
  function capWhy(s) {
    var parts = [], u = untested(s).length;
    if (s.capped_by.length) parts.push(plural(s.capped_by.length, 'severity-5 red check'));
    if (u) parts.push(plural(u, 'severity-5 check') + ' not tested');
    return parts.join(' and ');
  }
  function losers(s) { return Object.keys(s.contributions).filter(function (id) { return s.contributions[id] < 0; }).sort(function (a, b) { return s.contributions[a] - s.contributions[b] || (a < b ? -1 : 1); }); }
  // What fixing one check would do to the score: re-scored with the server's own arithmetic (simWith), so the points
  // it recovers and any move in the cap are exact for today's results. A future run can still differ, hence "about".
  function fixes(data) {
    var s = data.score;
    // without the browser's own scoring (derive), only the server's points per check are shown
    if (!data.base) return losers(s).map(function (id) { return { id: id, back: -s.contributions[id], gain: null, after: null, lifts: false, newCap: null, plain: true }; });
    return losers(s).map(function (id) {
      var one = gainOf(data, [id]), back = -s.contributions[id];
      return { id: id, back: back, gain: one.gain, after: one.after.score, lifts: s.capped_by.indexOf(id) >= 0, newCap: one.after.cap };
    }).sort(function (a, b) { return ((b.gain || 0) - (a.gain || 0)) || ((b.lifts ? 1 : 0) - (a.lifts ? 1 : 0)) || (b.back - a.back); });
  }
  // One "top risk" insight: status, severity, points lost, what we found, why it matters and what to do.
  function riskCard(data, id) {
    var s = data.score, c = chk(data, id), r = data.snapshot.results[id] || {};
    return insightCard({ status: r.status, sev: c.severity, pillar: (PILLAR[c.pillar] || {}).label || c.pillar || '', id: id, pts: '−' + pts(s.contributions[id]) + ' pts', title: title(data, id), found: foundOf(data, id), why: whyOf(c), todo: nextOf(c) });
  }
  // One "fix first" action: what to do, the points it recovers and what happens to the cap.
  function fixCard(data, f, i) {
    var s = data.score, c = chk(data, f.id), r = data.snapshot.results[f.id] || {}, d = el('div', 'h-fix'), body = el('div', 'ds-stack ds-stack--tight'), hd = el('div', 'h-fix-head'), nm = el('div');
    add(nm, el('div', 'h-t', title(data, f.id)), add(el('div', 'h-st'), badge(r.status), el('span', 'ds-insight__id', f.id)));
    var held = f.gain !== null && f.gain < Math.round(f.back), big = el('div', 'h-gain', '+' + pts(held || f.gain === null ? f.back : f.gain) + ' pts');
    if (held || f.gain === null) add(big, el('small', null, 'uncapped'));
    add(hd, nm, big);
    add(body, hd, el('p', 'h-small', nextOf(c)));
    var others = s.capped_by.length - 1, unt = untested(s).length, note;
    if (f.plain) note = 'The points this check loses on the uncapped score. What clearing it does to the total and the cap is not worked out here.';
    else if (f.gain === null) note = 'These points come back on the next scored run. No total is shown until coverage reaches 60%.';
    else if (f.lifts && f.gain > 0) note = (f.newCap ? 'Also moves the cap up to ' + f.newCap : 'Also clears the last severity-5 red, so the cap is lifted') + '. Score after: about ' + f.after + '.';
    else if (f.lifts && !others && unt) note = 'Clears the last severity-5 red. The total stays at ' + s.cap + ' until the ' + (unt === 1 ? 'severity-5 check that was not tested is' : unt + ' severity-5 checks that were not tested are') + ' run.';
    else if (f.lifts) note = 'Clears one of the ' + s.capped_by.length + ' severity-5 reds behind the cap. The total stays at ' + s.cap + ' until the other ' + (others === 1 ? 'one is' : others + ' are') + ' cleared too; then these points count.';
    else if (held && unt) note = 'These points count as soon as the cap lifts. Until then the total stays at ' + s.cap + ', held by ' + capWhy(s) + '.';
    else if (held) note = 'These points count as soon as the cap lifts. Until the severity-5 red' + (s.capped_by.length === 1 ? ' is' : 's are') + ' cleared the total stays at ' + s.cap + '.';
    else note = 'Score after: about ' + f.after + '.';
    add(body, el('p', 'ds-meta', note));
    add(d, el('div', 'h-n', i + 1), body);
    return d;
  }
  function idList(data, ids, tail) {
    var ul = el('ul', 'h-plain');
    ids.forEach(function (id) { var li = el('li'); add(li, el('span', 'ds-mono', id + ' ')); li.appendChild(document.createTextNode(title(data, id) + (tail ? tail(id) : ''))); ul.appendChild(li); });
    return ul;
  }
  // Caps in plain words: what holds the score down, split into red severity-5 checks and ones that were not tested.
  function renderCaps(data, cx) {
    var s = data.score, unt = untested(s);
    if (!s.cap) {
      add(cx, callout('good', 'No cap applies: no severity-5 check is red and none was left untested. A red one holds the score at 669 at most (three or more: 579); one that is not tested holds it at 669.'));
      return;
    }
    var line = el('div', 'h-capline');
    if (s.uncapped === null) add(line, el('span', 'h-big', s.cap), el('span', 'ds-meta', 'the cap that will apply once this run is scored'));
    else if (s.uncapped > s.cap) add(line, el('span', 'h-was', s.uncapped), el('span', 'h-big', s.cap), el('span', 'ds-meta', 'capped: ' + (s.uncapped - s.cap) + ' points held back'));
    else add(line, el('span', 'h-big', s.uncapped), el('span', 'ds-meta', 'a cap of ' + s.cap + ' applies but the score is already under it'));
    add(cx, line);
    if (s.capped_by.length) {
      add(cx, el('p', 'h-small', 'A severity-5 check is one an auditor would report on its own. While ' + (s.capped_by.length === 1 ? 'one is' : s.capped_by.length + ' are') + ' red, the score cannot go above ' + capFor(s.capped_by.length) + ' (the top of ' + (s.capped_by.length >= 3 ? 'Poor' : 'Fair') + '), however good everything else is. One or two reds cap at 669; three or more cap at 579.'));
      add(cx, lab('Red severity-5 checks'), idList(data, s.capped_by));
    }
    if (unt.length) {
      add(cx, el('p', 'h-small', 'A severity-5 check that did not run is not a pass. While ' + (unt.length === 1 ? 'one is' : unt.length + ' are') + ' not tested, the score cannot go above 669 (the top of Fair), even when every check that ran is green.'));
      add(cx, lab('Severity-5 checks not tested'), idList(data, unt));
    }
  }
  function reasonText(data, n) { var r = data.snapshot.results[n.check], d = r && r.detail; return n.reason + (d && REASON[d] ? ': ' + REASON[d] : ''); }
  // What was not tested: checks of this run with no result (and why), the people and payroll line, and the
  // severity-5 checks no pack can run yet, which the score does not cover at all.
  function renderNotTested(data) {
    var s = data.score, box = $('nottested'), nt = s.not_tested || [], reach = s.catalogue_reach || {}, cant = reach.top_severity_not_runnable || [];
    box.replaceChildren();
    add(box, lab('In this run'));
    if (!nt.length) add(box, callout('good', 'Every check a pack can run returned a result.'));
    else {
      var by = {};
      nt.forEach(function (n) { by[n.check] = n; });
      add(box, idList(data, nt.map(function (n) { return n.check; }), function (id) { return ' · severity ' + by[id].severity + ' · ' + reasonText(data, by[id]) + (by[id].caps ? ' · caps the score at 669' : ''); }));
    }
    if (s.not_run && s.not_run.line) add(box, el('p', 'h-small', s.not_run.line));
    add(box, lab('Critical checks we can\'t run yet'));
    if (!cant.length) add(box, el('p', 'h-small h-muted', 'None: every severity-5 check in the catalogue can run.'));
    else {
      add(box, callout('warning', plural(cant.length, 'severity-5 check') + ' in the catalogue ' + (cant.length === 1 ? 'has' : 'have') + ' no automated test yet. The score does not cover ' + (cant.length === 1 ? 'it' : 'them') + ': do not read a good score as a pass on ' + (cant.length === 1 ? 'this' : 'these') + '.'));
      add(box, idList(data, cant));
    }
  }
  // Per framework: how many of the mapped checks were tested, passed, amber, failed and not tested.
  function renderFrameworks(data) {
    var box = $('frameworks'), rows = data.score.frameworks || []; box.replaceChildren();
    if (!rows.length) { add(box, el('p', 'h-small h-muted', 'No check in this run is mapped to a framework.')); return; }
    add(box, table(['Framework', 'Checks', 'Tested', 'Passed', 'Amber', 'Failed', 'Not tested'], function (i) { return i > 0; },
      rows.map(function (r) { return [r.framework, r.checks, r.tested, r.passed, r.amber, r.failed, r.not_tested]; })));
    add(box, el('p', 'ds-meta', 'A check counts under every framework it gives evidence for. Counts cover the checks a pack can run, not the whole catalogue.'));
  }
  function renderInsights(data) {
    var s = data.score, snap = data.snapshot, lost = losers(s), total = lost.reduce(function (t, id) { return t - s.contributions[id]; }, 0);
    var fx = fixes(data), top3 = fx.slice(0, 3);
    var head;
    if (s.score === null) head = 'Not scored yet: only ' + pct(s.coverage) + ' of the runnable checks returned a result, and a score needs 60%.';
    else {
      head = s.band + ', ' + s.score + ' out of 850.';
      if (s.cap && s.uncapped > s.score) head += ' Held at ' + s.cap + ' by ' + capWhy(s) + '; without the cap it would be ' + s.uncapped + '.';
      if (lost.length) head += ' ' + plural(lost.length, 'check') + (lost.length === 1 ? ' loses ' : ' lose ') + pts(total) + ' points' + (lost.length === 1 ? '.' : ' between them.');
      else head += ' No scored check lost points.';
    }
    $('headline').textContent = head;

    var rk = $('risks'); rk.replaceChildren();
    if (!s.reason_codes.length) add(rk, s.score === null
      ? callout('info', 'There is too little evidence to rank findings. Review the checks that could not run.')
      : callout('good', 'No scored check lost points in this run.'));
    s.reason_codes.forEach(function (id) { rk.appendChild(riskCard(data, id)); });

    var fb = $('fixes'); fb.replaceChildren();
    if (!top3.length) add(fb, callout('good', 'Nothing to fix: every scored check is green.'));
    top3.forEach(function (f, i) { fb.appendChild(fixCard(data, f, i)); });
    if (top3.length > 1 && s.score !== null && data.base) {
      var left = s.capped_by.filter(function (c) { return !top3.some(function (f) { return f.id === c; }); });
      var untLeft = untested(s).length, after = gainOf(data, top3.map(function (f) { return f.id; })).after.score;
      add(fb, el('p', 'h-small h-together', 'All ' + (top3.length === 3 ? 'three' : 'of these') + ' together: about ' + s.score + ' to ' + after + ' (' + BANDS[bandOf(after)][2] + ')' + (left.length ? ', still capped by ' + left.join(', ') + '.' : untLeft ? ', still capped until ' + plural(untLeft, 'severity-5 check') + (untLeft === 1 ? ' is' : ' are') + ' tested.' : s.cap ? ', with the cap lifted.' : '.')));
    }

    var cx = $('capx'); cx.replaceChildren();
    renderCaps(data, cx);

    var cv = $('covx'); cv.replaceChildren();
    add(cv, meterBar(s.coverage * 100, s.coverage < 0.6 ? 'warning' : '1', 'Coverage ' + pct(s.coverage) + '; a score needs 60%', 60, 'needs 60%'));
    var notRun = Object.keys(snap.results).filter(function (id) { var st = snap.results[id].status; return st === 'error' || st === 'skipped'; });
    add(cv, el('p', 'h-small', 'Coverage is ' + pct(s.coverage) + ': the share, by weight, of the runnable checks that gave a green, amber or red result. '
      + (notRun.length ? plural(notRun.length, 'check') + ' did not return a result, so ' + (notRun.length === 1 ? 'it is' : 'they are') + ' left out of the average rather than counted as red.' : 'Every runnable check returned a result.')
      + (s.score === null ? ' Under 60% the page shows no score, because too little was measured to trust one.' : '')));
    if (notRun.length) {
      var by = {}; notRun.forEach(function (id) { var r = snap.results[id], k = STATUS[r.status].label + (r.detail ? ': ' + (REASON[r.detail] || r.detail) : ''); (by[k] = by[k] || []).push(id); });
      var ul2 = el('ul', 'h-plain');
      Object.keys(by).forEach(function (k) { var li = el('li'); li.appendChild(document.createTextNode(k + ' (' + by[k].length + '): ')); add(li, el('span', 'ds-mono', by[k].join(', '))); ul2.appendChild(li); });
      add(cv, ul2);
    }
    if (s.catalogue_reach) add(cv, el('p', 'ds-meta', 'Separately, ' + s.catalogue_reach.runnable + ' of the ' + s.catalogue_reach.total + ' checks in the catalogue can run against a tenant today. The rest are defined but not yet automated, and do not affect coverage.'));
  }

  /* ---------- the score in numbers: design system statTile() skeletons, filled in here ---------- */
  function stat(key, value, note) { var v = $('sv-' + key); v.textContent = String(value); v.className = 'ds-stat__value' + (typeof value === 'number' || /^[\d.,%−+-]+$/.test(String(value)) ? '' : ' h-word'); $('sn-' + key).textContent = note; }
  function kv(parent, k, v) { var d = el('div', 'h-kv'); add(d, el('span', null, k), el('span', null, v)); parent.appendChild(d); }
  function renderFacts(data) {
    var s = data.score, snap = data.snapshot, f = $('facts'), lost = losers(s), total = lost.reduce(function (t, id) { return t - s.contributions[id]; }, 0);
    var count = counts(data);
    stat('scored', count.red + count.amber + count.green, 'Of ' + count.total + ' checks in this run');
    stat('attention', count.red + count.amber, 'Red or amber results');
    var mix = $('runmix');
    mix.replaceChildren();
    if (count.total) add(mix, mixBar(count), mixLegend(count));
    else mix.appendChild(el('p', 'ds-empty', 'No checks returned a result.'));
    stat('cov', pct(s.coverage), s.score === null ? 'Under the 60% a score needs, so no number is shown.' : 'Of the runnable checks, by weight. A score needs 60%.');
    stat('unc', s.uncapped === null ? 'Not scored' : s.uncapped, s.uncapped === null ? 'No number until coverage reaches 60%.' : s.cap && s.uncapped > s.score ? (s.uncapped - s.score) + ' points held back by the cap.' : 'No points held back by a cap.');
    stat('cap', s.cap || 'None', s.cap ? s.capped_by.map(function (id) { return id + ' red'; }).concat(untested(s).map(function (id) { return id + ' not tested'; })).join(', ') : 'No severity-5 check is red or untested.');
    stat('lost', lost.length ? pts(total) : '0', lost.length ? plural(lost.length, 'check') + (lost.length === 1 ? ' loses' : ' lose') + ' points on the uncapped score.' : 'No scored check lost points.');
    f.replaceChildren();
    if (s.catalogue_reach) kv(f, 'Catalogue checks runnable', s.catalogue_reach.runnable + ' of ' + s.catalogue_reach.total);
    kv(f, 'Extracted', when(snap.extracted_at));
    kv(f, 'Packs', (snap.packs || []).map(function (p) { return p.title; }).join(', ') || 'none');
    kv(f, 'Scoring version', s.scoring_version + ' / catalogue ' + (snap.catalogue_version || '?'));
    $('disclaimer').textContent = s.disclaimer || 'This score is a diagnostic of the checks that ran. It is not an audit opinion.';
  }

  /* ---------- pillars: a stat tile each, with the band scale and the status mix ---------- */
  function counts(data, filter) {
    var n = { red: 0, amber: 0, green: 0, error: 0, skipped: 0, total: 0 };
    Object.keys(data.snapshot.results).forEach(function (id) { if (filter && !filter(id)) return; var st = data.snapshot.results[id].status; if (n[st] !== undefined) { n[st]++; n.total++; } });
    return n;
  }
  function mixText(n) { return ORDER.filter(function (st) { return n[st]; }).map(function (st) { return n[st] + ' ' + STATUS[st].label.toLowerCase(); }); }
  // segmentedBar(): one whole split into statuses, each part with a tooltip, and a legend that carries the counts.
  function mixBar(n) {
    var g = svgBox('ds-segbar', 10, mixText(n).join(', ') || 'no results'), acc = 0;
    ORDER.forEach(function (st) { if (!n[st]) return; var w = n[st] / n.total * 100; g.appendChild(tip(sv('rect', { 'class': 'ds-seg ds-s' + DS[st], x: acc.toFixed(2) + '%', y: 0, width: w.toFixed(2) + '%', height: 10 }), n[st] + ' ' + STATUS[st].label.toLowerCase() + ' (' + Math.round(w) + '%)')); acc += w; });
    return g;
  }
  function mixLegend(n) { var lg = el('ul', 'ds-legend'); ORDER.forEach(function (st) { if (n[st]) lg.appendChild(legendItem('ds-s' + DS[st], n[st] + ' ' + STATUS[st].label.toLowerCase())); }); return lg; }
  function bandScale(score) {
    var bi = score === null ? -1 : bandOf(score), g = svgBox('h-scale', 16, score === null ? 'not scored' : 'Sub-score ' + score + ' on a scale of 300 to 850');
    BANDS.forEach(function (b, i) { g.appendChild(tip(sv('rect', { 'class': 'ds-b' + b[3] + (i === bi ? '' : ' h-dim'), x: ((b[0] - 300) / 550 * 100).toFixed(2) + '%', y: 4, width: ((b[1] - b[0]) / 550 * 100 - 0.6).toFixed(2) + '%', height: 8, rx: 2 }), b[2] + ': ' + b[0] + ' to ' + (i === 4 ? 850 : b[1] - 1))); });
    if (score !== null) g.appendChild(at((score - 300) / 550 * 100, sv('rect', { 'class': 'h-mark', x: -3, y: 0, width: 6, height: 16, rx: 3 })));
    return g;
  }
  var px = {};
  function renderPillars(data) {
    var s = data.score;
    PILLARS.forEach(function (k) {
      var v = s.pillars[k], n = counts(data, function (id) { return chk(data, id).pillar === k; });
      stat('p-' + k, v.score === null ? '--' : v.score, v.score === null ? (!v.checks ? 'No runnable checks yet' : v.scored ? 'Not scored: coverage of the run is under 60%' : 'Not scored: no check returned a result') : BANDS[bandOf(v.score)][2]);
      if (!px[k]) { px[k] = el('div', 'h-px'); $('p-' + k).appendChild(px[k]); }
      px[k].replaceChildren();
      add(px[k], bandScale(v.score), add(el('div', 'h-ends'), el('span', null, '300'), el('span', null, '850')));
      if (n.total) add(px[k], mixBar(n), mixLegend(n));
      add(px[k], el('span', 'ds-stat__note', v.scored + ' of ' + v.checks + ' checks scored · coverage ' + pct(v.coverage)));
    });
  }

  /* ---------- what-if: the same scoring in the browser (health/whatif.mjs) ---------- */
  function statusesOf(snap) { var o = {}, r = (snap && snap.results) || {}; Object.keys(r).forEach(function (id) { o[id] = r[id].status; }); return o; }
  // Runs in a row each check was red at the end of this list of snapshots: simScore's prior argument (the repeat weight).
  function redRunsOf(snaps) {
    var out = {};
    if (!snaps.length) return out;
    Object.keys((snaps[snaps.length - 1] || {}).results || {}).forEach(function (id) {
      var n = 0;
      for (var i = snaps.length - 1; i >= 0; i--) { var r = (snaps[i].results || {})[id]; if (r && r.status === 'red') n++; else break; }
      if (n) out[id] = n;
    });
    return out;
  }
  // The score if the ticked checks came back green. Exact: same arithmetic, same weights, same caps as the server.
  function simWith(data, fixed) {
    var st = statusesOf(data.snapshot), ids = Object.keys(fixed || {});
    for (var i = 0; i < ids.length; i++) if (fixed[ids[i]]) st[ids[i]] = 'green';
    return SIMFN(data.sim.config, data.sim.checks, st, data.prior || {});
  }
  // Everything the browser works out for itself: the base score (which must equal the server's), the previous run's
  // points per check (for the factor arrows) and the statuses of every run kept here (for streaks and badges).
  function derive(data, hist) {
    data.snaps = hist.concat([data.snapshot]);
    // An answer with no scoring model (an older server) leaves the browser nothing to re-score with, so the three
    // cards that need one are left out rather than guessing.
    if (!data.sim || !data.sim.checks) { data.simOk = false; data.base = null; return data; }
    data.prior = redRunsOf(hist);
    data.prevSim = hist.length ? SIMFN(data.sim.config, data.sim.checks, statusesOf(hist[hist.length - 1]), redRunsOf(hist.slice(0, -1))) : null;
    data.base = simWith(data, {});
    var s = data.score;
    // If the browser and the server ever disagreed, its numbers would mislead: every card that uses them is left out.
    data.simOk = data.base.score === s.score && data.base.uncapped === s.uncapped && (data.base.cap || null) === (s.cap || null) && data.base.band === s.band;
    if (!data.simOk) data.base = null; // factors, next best fix and Fix first then show nothing worked out in the browser
    return data;
  }
  function fixable(data) { // what the simulator offers: the checks losing points, then the untested ones behind the cap
    var s = data.score, out = losers(s).slice();
    untested(s).forEach(function (id) { if (out.indexOf(id) < 0 && data.snapshot.results[id]) out.push(id); });
    return out;
  }
  function gainOf(data, ids) {
    var fixed = {}; ids.forEach(function (id) { fixed[id] = true; });
    var after = simWith(data, fixed), base = data.base;
    return { after: after, gain: after.score === null || base.score === null ? null : after.score - base.score };
  }

  /* ---------- score factors: a grade, an impact level, points lost and the move since the last run ---------- */
  function factorOf(data, id) {
    var a = list(chk(data, id).impact_area)[0] || '';
    for (var i = 0; i < FACTORS.length; i++) if (FACTORS[i].areas.indexOf(a) >= 0) return FACTORS[i];
    return FACTORS[FACTORS.length - 1];
  }
  function factorRows(data) {
    var base = data.base, prev = data.prevSim, s = data.score, by = {}, rows = [];
    FACTORS.forEach(function (f) { by[f.key] = { f: f, ids: [], scored: 0, lost: 0, max: 0, was: null, caps: [] }; rows.push(by[f.key]); });
    data.sim.checks.forEach(function (c) {
      var id = c[0], r = by[factorOf(data, id).key];
      r.ids.push(id);
      if (base.contributions[id] !== undefined) { r.scored++; r.lost += -base.contributions[id]; r.max += base.stake[id]; }
      if (s.capped_by.indexOf(id) >= 0 || untested(s).indexOf(id) >= 0) r.caps.push(id);
      if (prev && prev.contributions[id] !== undefined) r.was = (r.was || 0) + -prev.contributions[id];
    });
    var total = rows.reduce(function (t, r) { return t + r.max; }, 0) || 1;
    rows.forEach(function (r) {
      r.share = r.max ? 1 - r.lost / r.max : null;                       // what this group earned of what it could
      r.grade = r.share === null ? null : bandOf(300 + 550 * r.share);    // the same five bands as the score itself
      r.weight = r.max / total;                                          // how far it can move the score
      r.level = r.weight >= 0.25 ? 'High' : r.weight >= 0.1 ? 'Medium' : 'Low';
      r.move = r.was === null ? null : r.was - r.lost;                   // points it stopped losing since last run
    });
    return rows.filter(function (r) { return r.ids.length; }).sort(function (a, b) { return b.lost - a.lost || b.max - a.max; });
  }
  function arrow(move) {
    if (move === null) return el('span', 'ds-delta', 'first run');
    if (Math.abs(move) < 0.05) return el('span', 'ds-delta', 'No change'); // under what one decimal shows
    return el('span', 'ds-delta ds-delta--' + (move > 0 ? 'good' : 'bad'), (move > 0 ? '▲ ' : '▼ ') + pts(move) + ' pts vs last run');
  }
  function gradeChip(i, word) { var g = el('span', 'h-grade'); add(g, el('i', 'h-gb' + i)); g.appendChild(document.createTextNode(word)); return g; }
  function factorCard(data, r) {
    var d = el('div', 'h-fac'), h = el('div', 'h-fac-h'), nm = el('div', 'h-fac-n');
    add(nm, el('span', 'h-fac-name', r.f.label), r.grade === null ? el('span', 'ds-tag ds-tag--plain', 'Not scored') : gradeChip(r.grade, BANDS[r.grade][2]),
      el('span', 'ds-tag ds-tag--plain', r.level + ' impact'));
    add(h, nm, el('span', 'h-pts' + (r.lost > 0 ? ' h-loss' : ''), r.lost > 0 ? '−' + pts(r.lost) + ' pts' : 'no points lost'));
    add(d, h, el('p', 'h-small h-muted', r.f.what));
    if (r.max) add(d, meterBar(r.share * 100, r.grade >= 3 ? 'good' : r.grade >= 1 ? 'warning' : 'critical', r.f.label + ': earning ' + Math.round(r.share * 100) + '% of its points'));
    var foot = el('div', 'h-fac-foot');
    add(foot, el('span', null, r.scored + ' of ' + plural(r.ids.length, 'check') + ' scored · worth up to ' + pts(r.max) + ' points'), arrow(r.move));
    add(d, foot);
    if (r.caps.length) add(d, el('p', 'h-small', 'Holds the cap: ' + r.caps.join(', ') + '.'));
    if (r.lost > 0 && data.simOk) {
      var mine = fixable(data).filter(function (id) { return factorOf(data, id).key === r.f.key; });
      if (mine.length) {
        var b = el('button', 'h-link', 'Simulate fixing this group (' + plural(mine.length, 'check') + ')');
        b.setAttribute('type', 'button');
        b.addEventListener('click', function () { simSet(data, Object.keys(simOn).filter(function (id) { return simOn[id]; }).concat(mine)); });
        add(d, b);
      }
    }
    return d;
  }
  function renderFactors(data) {
    var box = $('faclist');
    $('faccard').hidden = !data.base;
    if (!data.base) return;
    var rows = factorRows(data); box.replaceChildren();
    if (data.score.score === null) add(box, callout('warning', 'This run is not scored: coverage is under 60%. The grades below cover only the checks that returned a result, so they are not a verdict on the tenant.'));
    rows.forEach(function (r) { box.appendChild(factorCard(data, r)); });
    var worst = rows.filter(function (r) { return r.lost > 0; })[0];
    $('facnote').textContent = 'A grade compares what a group earned with what it could earn, on the same five bands as the score. Impact is the share of the score the group can move: '
      + (worst ? worst.f.label + ' is costing the most today (' + pts(worst.lost) + ' points).' : 'no group is losing points today.');
  }

  /* ---------- what-if simulator ---------- */
  var simOn = {}, simBox = {};
  function simRow(data, id) {
    var r = data.snapshot.results[id] || {}, c = chk(data, id), row = el('div', 'h-simrow'), body = el('div'), cb = el('input');
    var one = gainOf(data, [id]), untested_ = r.status === 'error' || r.status === 'skipped';
    cb.setAttribute('type', 'checkbox'); cb.setAttribute('id', 'sim-' + id); cb.checked = !!simOn[id];
    simBox[id] = cb;
    // only the projection is redrawn on a tick, so the box the person just used keeps the focus
    cb.addEventListener('change', function () { simOn[id] = !!cb.checked; simOut(data); });
    var lb = el('label', null, title(data, id)); lb.setAttribute('for', 'sim-' + id);
    add(body, lb, add(el('div', 'h-st'), badge(r.status), el('span', 'ds-insight__id', id), c.severity ? sevChip(c.severity) : null,
      el('span', 'h-m', untested_ ? 'run it and pass it' : '−' + pts(data.base.contributions[id] || 0) + ' pts now')));
    add(row, cb, body, el('span', 'h-pts h-gainc', one.gain === null ? '+?' : '+' + pts(one.gain) + ' pts'));
    return row;
  }
  // The projection: the number, the band, the move and the cap. Redrawn on every tick; the rows are not.
  function simOut(data) {
    var out = $('simout'), bandbox = $('simband'), s = data.score;
    var ids = fixable(data), picked = ids.filter(function (id) { return simOn[id]; }), now = gainOf(data, picked), after = now.after;
    out.replaceChildren(); bandbox.replaceChildren();
    if (!ids.length) { add(out, callout('good', 'Nothing to simulate: every scored check is green and nothing severity-5 is untested.')); $('simnote').textContent = ''; return; }
    var head = el('div');
    add(head, el('div', 'h-big', after.score === null ? 'Not scored' : String(after.score)), el('div', 'ds-score__band', after.band));
    add(out, head);
    if (s.score !== null && after.score !== null) add(out, add(el('div'), el('div', 'ds-delta' + (now.gain > 0 ? ' ds-delta--good' : ''), (now.gain > 0 ? '▲ +' : '') + (now.gain ? pts(now.gain) : 'No change') + (now.gain ? ' points' : '')), el('div', 'ds-meta', 'from ' + s.score + ' today')));
    add(out, add(el('div'), el('div', 'h-small', plural(picked.length, 'fix', 'fixes') + ' ticked of ' + ids.length), el('div', 'ds-meta', after.cap ? 'cap ' + after.cap + (after.uncapped !== null && after.uncapped > after.cap ? ', holding back ' + (after.uncapped - after.cap) + ' points' : '') : 'no cap')));
    add(bandbox, bandScale(after.score), add(el('div', 'h-ends'), el('span', null, '300'), el('span', null, '850')));
    var note;
    if (data.base.uncapped === null) note = after.score === null
      ? 'Today\'s run is not scored, and it still would not be with ' + (picked.length ? 'these ticked' : 'nothing ticked') + ': coverage would be ' + pct(after.coverage) + ', and a score needs 60%. Tick the checks that did not run.'
      : 'Today\'s run is not scored, so there is nothing to compare with. With these ticked, coverage would reach ' + pct(after.coverage) + ' and the run would score ' + after.score + '.';
    else if (!picked.length) note = 'Nothing ticked, so this is today\'s score. Tick a check to see what clearing it would do.';
    else if (after.cap && after.uncapped !== null && after.uncapped > after.cap) note = 'These fixes earn ' + pts(after.uncapped - data.base.uncapped) + ' points, but the cap at ' + after.cap + ' holds the total down until ' + (after.capped_by.length ? plural(after.capped_by.length, 'severity-5 red') + ' clears' : plural(after.not_tested_cap_by.length, 'untested severity-5 check') + ' is run') + '.';
    else note = 'The arithmetic is the server\'s, on today\'s results. A real run can differ: the tenant moves, and a red that has been open three runs carries extra weight until it clears.';
    $('simnote').textContent = note;
  }
  function renderSim(data) {
    var card = $('simcard'), box = $('simrows');
    if (!data.simOk || !data.base) { card.hidden = true; return; }
    card.hidden = false;
    simBox = {}; box.replaceChildren();
    fixable(data).forEach(function (id) { box.appendChild(simRow(data, id)); });
    simOut(data);
  }
  // Tick a set of fixes from somewhere else on the page (the factor panel, "tick the top three") and redraw.
  function simSet(data, ids) {
    simOn = {};
    ids.forEach(function (id) { simOn[id] = true; });
    Object.keys(simBox).forEach(function (id) { simBox[id].checked = !!simOn[id]; });
    simOut(data);
  }

  /* ---------- next best fix: points for the work ---------- */
  // The catalogue carries no effort, so the size of the job is estimated from the failing records and labelled as one.
  function effortOf(data, id) {
    var r = data.snapshot.results[id] || {}, n = r.failing;
    if (r.status === 'error' || r.status === 'skipped') return { label: 'Unknown', weight: 2.5, why: 'the check has not run yet, so there is nothing to size' };
    if (n === null || n === undefined) return { label: 'Medium', weight: 2.5, why: 'no record count, so this is a middling estimate' };
    if (n <= 5) return { label: 'Small', weight: 1, why: plural(n, 'record') + ' to put right' };
    if (n <= 50) return { label: 'Medium', weight: 2.5, why: n + ' records to put right' };
    return { label: 'Large', weight: 5, why: n + ' records to put right, so plan it as a piece of work' };
  }
  function renderNBF(data) {
    var box = $('nbf');
    $('nbfcard').hidden = !data.base;
    if (!data.base) return;
    box.replaceChildren();
    var rows = fixable(data).map(function (id) {
      var one = gainOf(data, [id]), e = effortOf(data, id), gain = one.gain === null ? -data.base.contributions[id] || 0 : one.gain;
      return { id: id, gain: gain, e: e, value: gain / e.weight, lifts: data.score.capped_by.indexOf(id) >= 0 || untested(data.score).indexOf(id) >= 0 };
    }).sort(function (a, b) { return b.value - a.value || b.gain - a.gain || (a.id < b.id ? -1 : 1); }).slice(0, 5);
    if (!rows.length) { add(box, callout('good', 'Nothing to rank: every scored check is green.')); return; }
    var top = rows[0].value || 1;
    rows.forEach(function (r, i) {
      var d = el('div', 'h-fix'), body = el('div', 'ds-stack ds-stack--tight'), hd = el('div', 'h-fix-head'), nm = el('div');
      add(nm, el('div', 'h-t', title(data, r.id)), add(el('div', 'h-st'), badge((data.snapshot.results[r.id] || {}).status), el('span', 'ds-insight__id', r.id),
        el('span', 'h-m', r.e.label + ' job (estimate)')));
      add(hd, nm, el('div', 'h-gain', '+' + pts(r.gain) + ' pts'));
      add(body, hd, meterBar(r.value / top * 100, '1', title(data, r.id) + ': ' + pts(r.value) + ' points per unit of work'),
        el('p', 'h-small', nextOf(chk(data, r.id))),
        el('p', 'ds-meta', 'Sized ' + r.e.label.toLowerCase() + ' because ' + r.e.why + '. ' + (r.lifts ? 'It also moves the cap, which is why it ranks here. ' : '') + 'Effort is an estimate from the result, not a quote.'));
      add(d, el('div', 'h-n', i + 1), body);
      box.appendChild(d);
    });
  }

  /* ---------- progress: streaks, milestones, badges (this browser only) ---------- */
  function loadProg() { try { var p = JSON.parse(localStorage.getItem(PKEY) || '{}'); return p && typeof p === 'object' && !Array.isArray(p) ? p : {}; } catch (e) { return {}; } }
  function saveProg(p) { try { localStorage.setItem(PKEY, JSON.stringify(p)); } catch (e) { /* blocked storage: progress just is not remembered */ } }
  function newReds(a, b) { return Object.keys(b).filter(function (id) { return b[id] === 'red' && a[id] !== 'red'; }); }
  function progressOf(data) {
    var snaps = (data.snaps || []).map(statusesOf), tr = (data.trend || []).filter(function (p) { return p && typeof p.coverage === 'number'; });
    var fixed = 0, streak = 0, i;
    // a fix is a check that was red or amber in one run and green in the next, counted every time it happens
    for (i = 1; i < snaps.length; i++) Object.keys(snaps[i]).forEach(function (id) { if (snaps[i][id] === 'green' && (snaps[i - 1][id] === 'red' || snaps[i - 1][id] === 'amber')) fixed++; });
    for (i = snaps.length - 1; i >= 1; i--) { if (newReds(snaps[i - 1], snaps[i]).length) break; streak++; }
    var scores = tr.map(function (p) { return p.score; }).filter(function (v) { return v !== null; });
    var best = scores.length ? Math.max.apply(null, scores) : null, first = scores.length ? scores[0] : null;
    var firstIn = {}; // the first snapshot that reached each band
    tr.forEach(function (p, k) { if (p.score === null) return; var b = bandOf(p.score); for (var j = 0; j <= b; j++) if (firstIn[j] === undefined) firstIn[j] = k; });
    var s = data.score, n = { green: 0, amber: 0, red: 0 };
    Object.keys(data.snapshot.results).forEach(function (id) { var st = data.snapshot.results[id].status; if (n[st] !== undefined) n[st]++; });
    return { runs: snaps.length, fixed: fixed, streak: streak, best: best, first: first, firstIn: firstIn, trend: tr,
      noCritical: s.score !== null && s.capped_by.length === 0 && untested(s).length === 0, // nothing severity-5 red, and none left untested
      clean: n.green > 0 && n.amber === 0 && n.red === 0,                                      // of the checks that gave a result
      band: s.score === null ? null : bandOf(s.score) };
  }
  function badgeList(p) {
    var list_ = [
      { key: 'run1', label: 'First run', on: p.runs >= 1, note: 'You have read the tenant once.', todo: 'Run the checks once.' },
      { key: 'fix1', label: 'First fix', on: p.fixed >= 1, note: 'A check that was red or amber came back green.', todo: 'Turn one failing check green.' },
      { key: 'fix5', label: 'Five fixes', on: p.fixed >= 5, note: p.fixed + ' checks turned green across the runs kept here.', todo: 'Turn 5 checks green in total (' + p.fixed + ' so far).' },
      { key: 'fix10', label: 'Ten fixes', on: p.fixed >= 10, note: p.fixed + ' checks turned green across the runs kept here.', todo: 'Turn 10 checks green in total (' + p.fixed + ' so far).' },
      { key: 'streak3', label: 'Three clean runs', on: p.streak >= 3, note: p.streak + ' runs in a row with no new red.', todo: 'Three runs in a row with no new red (' + p.streak + ' so far).' },
      { key: 'good', label: 'Into Good', on: p.firstIn[2] !== undefined, note: 'The score reached 670 or more.', todo: 'Reach 670.' },
      { key: 'verygood', label: 'Into Very good', on: p.firstIn[3] !== undefined, note: 'The score reached 740 or more.', todo: 'Reach 740.' },
      { key: 'c700', label: '700 club', on: p.best !== null && p.best >= 700, note: 'Best score so far: ' + (p.best === null ? '--' : p.best) + '.', todo: 'Reach 700.' },
      { key: 'nocrit', label: 'No critical reds', on: p.noCritical, note: 'No severity-5 check is red and none was left untested, so no cap applies.', todo: 'Clear every severity-5 red and get every severity-5 check to run.' },
      { key: 'allgreen', label: 'All green', on: p.clean, note: 'Every check that gave a result is green.', todo: 'Get every check that gives a result to green.' }
    ];
    return list_;
  }
  function renderGame(data) {
    var p = progressOf(data), bl = badgeList(p), prog = loadProg(), seen = prog.seen && typeof prog.seen === 'object' ? prog.seen : {};
    var st = $('streak'); st.replaceChildren();
    function cell(k, v, note) { var d = el('div'); add(d, el('div', 'ds-stat__label', k), el('div', 'h-big', v), el('div', 'ds-meta', note)); return d; }
    add(st, cell('Streak', p.streak ? plural(p.streak, 'run') : 'None yet', p.streak ? 'in a row with no new red' : p.runs < 2 ? 'a streak starts on your second run' : 'the last run brought a new red'),
      cell('Checks turned green', String(p.fixed), 'from red or amber, across the ' + plural(p.runs, 'run') + ' kept here'),
      cell('Best score', p.best === null ? '--' : String(p.best), p.first !== null && p.best !== null && p.best > p.first ? pts(p.best - p.first) + ' points above your first scored run' : 'of the runs kept here'));
    var ms = $('milestones'); ms.replaceChildren();
    var lines = [];
    if (p.band !== null) {
      var nextTop = p.band >= 4 ? null : BANDS[p.band + 1][0];
      lines.push('Band today: ' + BANDS[p.band][2] + (nextTop === null ? ', the top band.' : '. ' + (nextTop - data.score.score) + ' points to ' + BANDS[p.band + 1][2] + '.'));
    }
    [2, 3, 4].forEach(function (b) { if (p.firstIn[b] !== undefined) lines.push('First reached ' + BANDS[b][2] + ' on ' + when((p.trend[p.firstIn[b]] || {}).extracted_at) + '.'); });
    if (p.noCritical) lines.push('No severity-5 check is red or untested: no cap applies.');
    if (!lines.length) lines.push('No milestone yet. The first one is a scored run: 60% coverage.');
    var ul = el('ul', 'h-plain');
    lines.forEach(function (t) { ul.appendChild(el('li', null, t)); });
    add(ms, lab('Milestones'), ul);
    var box = $('badges'); box.replaceChildren();
    var fresh = [];
    bl.forEach(function (b) {
      var isNew = b.on && !seen[b.key];
      if (isNew) fresh.push(b.label);
      var d = el('div', 'h-badge ' + (b.on ? 'on' : 'off') + (isNew ? ' new' : ''));
      add(d, el('span', 'h-medal', b.on ? '★' : '·'), add(el('div'), el('b', null, b.label), el('em', null, b.on ? b.note : b.todo)));
      if (!b.on) d.setAttribute('aria-disabled', 'true');
      box.appendChild(d);
    });
    if (fresh.length) { bl.forEach(function (b) { if (b.on) seen[b.key] = true; }); prog.seen = seen; saveProg(prog); }
    data.fresh = fresh;
  }

  /* ---------- progress to the next band, under the gauge ---------- */
  function renderNextBand(s) {
    var box = $('nextband'); box.replaceChildren();
    if (s.score === null) return;
    var bi = bandOf(s.score);
    if (bi >= 4) { add(box, el('p', 'h-small', 'Exceptional is the top band. Keep every severity-5 check green to stay here.')); return; }
    var lo = BANDS[bi][0], hi = BANDS[bi + 1][0], need = hi - s.score, held = s.cap !== null && s.cap !== undefined && s.cap < hi;
    add(box, lab('Progress to ' + BANDS[bi + 1][2]), meterBar((s.score - lo) / (hi - lo) * 100, held ? 'warning' : '1', s.score + ' of ' + hi + ' needed for ' + BANDS[bi + 1][2]),
      el('p', 'h-small', plural(need, 'point') + ' to ' + BANDS[bi + 1][2] + ' (' + hi + ')' + (held ? ', and the cap at ' + s.cap + ' has to lift first: nothing above it counts.' : '.')));
  }
  function renderTrend(data) {
    var box = $('trend'), key = $('trendkey'), tt = $('trendtable'); box.replaceChildren(); key.replaceChildren(); tt.replaceChildren();
    var pts_ = (data.trend || []).filter(function (p) { return p && typeof p.coverage === 'number'; }), n = pts_.length;
    var scored = pts_.filter(function (p) { return p.score !== null; });
    $('trendsum').textContent = !scored.length ? 'No scored run yet.'
      : scored.length === 1 ? 'One scored run so far: ' + scored[0].score + ', ' + scored[0].band + '. Run again later to see the line move.'
      : (function () {
        var a = scored[0], b = scored[scored.length - 1], d = b.score - a.score, best = Math.max.apply(null, scored.map(function (p) { return p.score; }));
        return (d > 0 ? 'Up ' + d + ' points' : d < 0 ? 'Down ' + Math.abs(d) + ' points' : 'Level') + ' over ' + plural(scored.length, 'scored run')
          + ', from ' + a.score + ' (' + a.band + ') to ' + b.score + ' (' + b.band + '). Best so far: ' + best + '.';
      })();
    if (!n) { add(box, el('p', 'h-small h-muted', 'No snapshots yet.')); return; }
    var W = Math.max(280, Math.min(900, box.clientWidth || 520)), H = 236, wide = W >= 430, m = { l: 36, r: wide ? 86 : 14, t: 18, b: 30 };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var X = function (i) { return m.l + (n === 1 ? pw / 2 : 10 + i * (pw - 20) / (n - 1)); }, Y = function (v) { return m.t + ph * (1 - (v - 300) / 550); };
    var g = sv('svg', { 'class': 'ds-svg', viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, role: 'img', 'aria-label': 'Score trend over ' + plural(n, 'snapshot') + '. Latest: ' + (pts_[n - 1].score === null ? 'not scored' : pts_[n - 1].score + ', ' + pts_[n - 1].band) + '. The table below lists every point.' });
    BANDS.forEach(function (b) {
      g.appendChild(sv('rect', { 'class': 'h-tband ds-b' + b[3], x: m.l, y: Y(b[1]).toFixed(1), width: pw, height: (Y(b[0]) - Y(b[1])).toFixed(1) }));
      if (wide) g.appendChild(sv('text', { x: m.l + pw + 8, y: ((Y(b[0]) + Y(b[1])) / 2 + 4).toFixed(1) }, b[2]));
    });
    [300, 580, 670, 740, 800, 850].forEach(function (v) {
      g.appendChild(sv('line', { 'class': 'ds-grid-line', x1: m.l, x2: m.l + pw, y1: Y(v).toFixed(1), y2: Y(v).toFixed(1) }));
      if (v !== 800) g.appendChild(sv('text', { 'class': 'ds-t-num', x: m.l - 6, y: (Y(v) + 4).toFixed(1), 'text-anchor': 'end' }, v));
    });
    var d = '', pen = false;
    pts_.forEach(function (p, i) { if (p.score === null) { pen = false; return; } d += (pen ? ' L ' : ' M ') + X(i).toFixed(1) + ' ' + Y(p.score).toFixed(1); pen = true; });
    if (d) g.appendChild(sv('path', { 'class': 'ds-line ds-s1', d: d.trim() }));
    var every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(pw / 62))));
    pts_.forEach(function (p, i) {
      var x = X(i), y = Y(p.score === null ? 300 : p.score), mark;
      if (p.score === null) mark = sv('circle', { 'class': 't-null', cx: x.toFixed(1), cy: y.toFixed(1), r: 4.5 });
      else if (p.restated) mark = sv('rect', { 'class': 't-rest', x: (x - 4.5).toFixed(1), y: (y - 4.5).toFixed(1), width: 9, height: 9, transform: 'rotate(45 ' + x.toFixed(1) + ' ' + y.toFixed(1) + ')' });
      else mark = sv('circle', { 'class': 't-dot ds-dot ds-s1', cx: x.toFixed(1), cy: y.toFixed(1), r: 4.5 });
      g.appendChild(mark);
      if (i % every === 0 || i === n - 1) if (i === n - 1 || (n - 1 - i) >= every * 0.6) g.appendChild(sv('text', { x: x.toFixed(1), y: H - 8, 'text-anchor': n === 1 ? 'middle' : i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle' }, String(p.extracted_at || '').slice(5, 10) || '#' + (i + 1)));
    });
    var lastP = pts_[n - 1];
    if (lastP.score !== null) g.appendChild(sv('text', { 'class': 'ds-t-strong ds-t-num', x: X(n - 1).toFixed(1), y: (Y(lastP.score) - 10).toFixed(1), 'text-anchor': n === 1 ? 'middle' : 'end' }, lastP.score));
    // one hover column per snapshot: the design system's tooltip (ui.js) shows its data-tip
    pts_.forEach(function (p, i) {
      var x0 = i === 0 ? 0 : (X(i - 1) + X(i)) / 2, x1 = i === n - 1 ? W : (X(i) + X(i + 1)) / 2;
      g.appendChild(tip(sv('rect', { 'class': 'ds-hit', x: x0.toFixed(1), y: 0, width: (x1 - x0).toFixed(1), height: H }),
        (p.score === null ? 'Not scored' : p.score + ' · ' + p.band) + ' · ' + when(p.extracted_at) + ' · '
        + (p.score === null ? 'coverage ' + pct(p.coverage) + ', under the 60% a score needs' : 'uncapped ' + p.uncapped + (p.cap ? ', cap ' + p.cap : '') + ' · coverage ' + pct(p.coverage))
        + (p.restated ? ' · restated: taken under an earlier catalogue, scoring version or parameter set' : '')));
    });
    add(box, g);

    key.appendChild(legendItem('ds-dot ds-s1', 'Scored run', 'dot'));
    if (pts_.some(function (p) { return p.restated; })) key.appendChild(legendItem('t-rest', 'Restated under today\'s catalogue', 'diamond'));
    if (pts_.some(function (p) { return p.score === null; })) key.appendChild(legendItem('t-null', 'Not scored (coverage under 60%), marked on the baseline', 'dot'));
    if (n === 1) add(key, el('li', null, 'One snapshot so far. Run again later to see the line.'));

    var det = el('details', 'ds-dataview');
    add(det, el('summary', null, 'Show as table'), table(['Extracted', 'Score', 'Band', 'Uncapped', 'Cap', 'Coverage', 'Note'], function (i) { return i > 0 && i !== 2 && i !== 6; },
      pts_.map(function (p) { return [when(p.extracted_at), p.score === null ? '--' : p.score, p.band, p.uncapped === null ? '--' : p.uncapped, p.cap || 'none', pct(p.coverage), p.restated ? 'Restated' : '']; })));
    tt.appendChild(det);
  }

  /* ---------- what moved ---------- */
  function renderMoved(data) {
    var m = $('moved'), lede = $('movedlede'); m.replaceChildren();
    if (!data.moved) { lede.textContent = 'Nothing to compare yet.'; add(m, callout('', 'This is the first snapshot in this browser. Run again later (the history stays here) to see which checks moved the score, and by how many points.')); return; }
    var mv = data.moved;
    if (mv.refused) {
      lede.textContent = 'Not compared with the last run.';
      add(m, callout('warning', mv.notes[0] || 'The previous run used a different parameter set.'));
      return;
    }
    lede.textContent = mv.delta === null ? 'Score change not available: one of the two runs was not scored.'
      : 'Score ' + mv.from + ' to ' + mv.to + ' (' + signed(mv.delta) + '; uncapped ' + signed(mv.uncapped_delta) + '). Bars show the points each check added or took away.';
    mv.notes.forEach(function (t) { add(m, callout('warning', t.charAt(0).toUpperCase() + t.slice(1) + '.')); });
    if (!mv.moves.length) { add(m, el('p', 'h-small h-muted', 'No check changed status or points.')); return; }
    var max = mv.moves.reduce(function (a, x) { return Math.max(a, Math.abs(x.points)); }, 0) || 1, rows = el('div');
    mv.moves.forEach(function (x) {
      var row = el('div', 'h-mv'), nm = el('div', 'h-mv-name'), st = el('div', 'h-st'), w = Math.abs(x.points) / max * 50;
      add(st, badge(x.from), el('span', 'h-muted', '→'), badge(x.to), el('span', 'ds-insight__id', x.check));
      add(nm, el('div', 'h-t h-small', title(data, x.check)), st);
      var dv = svgBox('h-dv', 14, signed(x.points) + ' points');
      if (x.points) dv.appendChild(tip(sv('rect', { 'class': x.points > 0 ? 'h-up' : 'h-down', x: (x.points > 0 ? 50 : 50 - w).toFixed(2) + '%', y: 0, width: Math.max(w, 0.8).toFixed(2) + '%', height: 14, rx: 3 }), title(data, x.check) + ': ' + signed(x.points) + ' points'));
      dv.appendChild(at(50, sv('line', { 'class': 'ds-axis-line', x1: 0, x2: 0, y1: -3, y2: 17 })));
      add(row, nm, dv, el('div', 'h-mv-val ds-delta' + (x.points > 0 ? ' ds-delta--good' : x.points < 0 ? ' ds-delta--bad' : ''), signed(x.points)));
      rows.appendChild(row);
    });
    add(m, rows, add(el('ul', 'ds-legend'), legendItem('h-up', 'Right of the line: points gained'), legendItem('h-down', 'Left: points lost')));
  }

  /* ---------- all checks: design system checkRow() (a line with the why, opening to the full insight) ---------- */
  function thresholds(data, id) {
    var r = data.snapshot.results[id], c = chk(data, id), rule = c.rule, d = el('div', 'h-wide'), s = data.score;
    if (r.metric !== null && r.metric !== undefined && rule && typeof rule.green_max === 'number' && typeof rule.amber_max === 'number') {
      add(d, lab('Result against the thresholds'));
      var hi = Math.max(r.metric, rule.amber_max, rule.green_max) * 1.25 || (rule.metric === 'rate' ? 0.05 : 4), g = rule.green_max / hi * 100, a = (rule.amber_max - rule.green_max) / hi * 100;
      var bar = svgBox('h-tbar', 20, 'Measured ' + fmtMetric(r, rule) + ' against thresholds: green up to ' + fmtThreshold(rule.green_max, rule) + ', amber up to ' + fmtThreshold(rule.amber_max, rule));
      if (g > 0) bar.appendChild(sv('rect', { 'class': 'ds-sgood', x: 0, y: 4, width: g.toFixed(2) + '%', height: 12 }));
      if (a > 0) bar.appendChild(sv('rect', { 'class': 'ds-swarning', x: g.toFixed(2) + '%', y: 4, width: a.toFixed(2) + '%', height: 12 }));
      bar.appendChild(sv('rect', { 'class': 'ds-scritical', x: (g + a).toFixed(2) + '%', y: 4, width: (100 - g - a).toFixed(2) + '%', height: 12 }));
      bar.appendChild(at(Math.min(100, r.metric / hi * 100), sv('rect', { 'class': 'h-mark', x: -3, y: 0, width: 6, height: 20, rx: 3 })));
      var lg = el('ul', 'ds-legend');
      add(lg, legendItem('ds-sgood', 'Green: up to ' + fmtThreshold(rule.green_max, rule)), rule.amber_max > rule.green_max ? legendItem('ds-swarning', 'Amber: up to ' + fmtThreshold(rule.amber_max, rule)) : null, legendItem('ds-scritical', 'Red: above ' + fmtThreshold(rule.amber_max, rule)), el('li', null, 'Marker: this run, ' + fmtMetric(r, rule)));
      add(d, bar, lg);
    }
    var cts = s.contributions[id], facts = [];
    if (cts !== undefined) facts.push(cts < 0 ? 'Costs ' + pts(cts) + ' points on the uncapped score' : 'Loses no points');
    else facts.push('Not scored in this run');
    if (s.capped_by.indexOf(id) >= 0) facts.push('one of the severity-5 reds behind the cap');
    if (untested(s).indexOf(id) >= 0) facts.push('a severity-5 check that was not tested, so it caps the score at 669');
    if (r.evidence && r.evidence.length) facts.push(plural(r.evidence.length, 'evidence id') + ' kept, hashed');
    add(d, el('p', 'ds-meta', facts.join(' · ') + '.'));
    return d;
  }
  function detail(data, id) {
    var c = chk(data, id), r = data.snapshot.results[id], s = data.score, lost = s.contributions[id];
    var a = insightCard({ status: r.status, sev: c.severity, pillar: (PILLAR[c.pillar] || {}).label || '', id: id, pts: lost < 0 ? '−' + pts(lost) + ' pts' : '', title: r.title || c.title || id, h: 'h4', found: foundOf(data, id), why: whyOf(c), todo: nextOf(c) });
    var g = el('div', 'h-dgrid'), tags = el('div', 'h-tags');
    add(g, thresholds(data, id), txt(c.why_it_matters) ? block('Business risk', txt(c.business_risk)) : null, block('Who is affected', txt(c.affected)), txt(c.next_step) ? block('How to fix', txt(c.fix_hint)) : null);
    list(c.impact_area).forEach(function (t) { add(tags, tag('Impact: ' + t)); });
    if (c.domain) add(tags, tag('Domain: ' + String(c.domain).replace(/_/g, ' ')));
    if (r.pack) add(tags, tag('Pack: ' + r.pack));
    add(g, block('Source', txt(c.source), 'h-wide'), add(el('div', 'h-wide'), tags));
    return add(a, g);
  }
  // checkRowNode(): one line with the title and the why, the measurement and points on the side. Its insight is
  // swapped for the full one (thresholds, risk, source) the first time the row opens.
  function renderRow(data, id) {
    var s = data.score, r = data.snapshot.results[id], c = chk(data, id), lost = s.contributions[id], built = false, metric = fmtMetric(r, c.rule), side = el('span', 'h-side');
    add(side, metric ? el('span', 'h-m', metric + (r.population != null && r.failing != null ? ' (' + r.failing + ' of ' + r.population + ')' : '')) : null,
      el('span', lost < 0 ? 'h-pts h-loss' : 'h-m', lost === undefined ? 'not scored' : lost < 0 ? '−' + pts(lost) + ' pts' : 'no points lost'));
    var d = dsn.checkRowNode(document, { status: DS[r.status] || 'neutral', title: r.title || c.title || id, why: whyOf(c).text, found: foundOf(data, id), todo: nextOf(c), side: side });
    var sm = d.children[0], tt = sm.children[0];
    d.removeChild(d.children[1]);
    before(tt, tt.children[0], el('span', 'ds-insight__id', id + (r.detail ? ' · ' + r.detail : '')));
    sm.children[1].children[1].textContent = label(r.status);
    function fill() { if (!built) { built = true; d.appendChild(detail(data, id)); } }
    d.open = !!view.open[id]; if (d.open) fill();
    d.addEventListener('toggle', function () { view.open[id] = !!d.open; if (d.open) fill(); });
    return d;
  }
  function renderChecks(data) {
    var s = data.score, snap = data.snapshot, all = Object.keys(snap.results), n = counts(data);
    var chips = $('fstatus'); chips.replaceChildren();
    ORDER.forEach(function (st) {
      if (!n[st]) return;
      var b = el('button', 'h-chip'); b.setAttribute('type', 'button'); b.setAttribute('aria-pressed', view.status[st] ? 'true' : 'false');
      add(b, badge(st), el('span', 'h-c', n[st]));
      b.addEventListener('click', function () { view.status[st] = !view.status[st]; renderChecks(data); });
      chips.appendChild(b);
    });
    var any = ORDER.some(function (st) { return view.status[st] && n[st]; }), q = view.q.toLowerCase();
    var ids = all.filter(function (id) {
      var r = snap.results[id], c = chk(data, id);
      if (any && !view.status[r.status]) return false;
      if (view.pillar && c.pillar !== view.pillar) return false;
      if (q && (id + ' ' + (r.title || '') + ' ' + (c.title || '') + ' ' + txt(c.why_it_matters) + ' ' + txt(c.impact_area) + ' ' + (c.domain || '')).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
    var rank = {}; ORDER.forEach(function (st, i) { rank[st] = i; });
    var cmp = {
      impact: function (a, b) { return (s.contributions[a] || 0) - (s.contributions[b] || 0) || rank[snap.results[a].status] - rank[snap.results[b].status]; },
      severity: function (a, b) { return (chk(data, b).severity || 0) - (chk(data, a).severity || 0) || (s.contributions[a] || 0) - (s.contributions[b] || 0); },
      status: function (a, b) { return rank[snap.results[a].status] - rank[snap.results[b].status] || (s.contributions[a] || 0) - (s.contributions[b] || 0); },
      id: function () { return 0; }
    }[view.sort] || function () { return 0; };
    ids.sort(function (a, b) { return cmp(a, b) || (a < b ? -1 : a > b ? 1 : 0); });
    $('fcount').textContent = ids.length === all.length ? plural(all.length, 'check') : ids.length + ' of ' + plural(all.length, 'check');
    var box = $('rows'); box.replaceChildren();
    if (!ids.length) { add(box, el('p', 'ds-empty', 'No checks match these filters.')); return; }
    function mix(list_) { var c = { red: 0, amber: 0, green: 0, error: 0, skipped: 0 }; list_.forEach(function (id) { c[snap.results[id].status]++; }); return mixText(c).join(', '); }
    function checklist(list_) { var cl = el('div', 'ds-checklist'); list_.forEach(function (id) { cl.appendChild(renderRow(data, id)); }); return cl; }
    if (view.group === 'pillar') {
      PILLARS.concat(['']).forEach(function (pk) {
        var mine = ids.filter(function (id) { return (PILLAR[chk(data, id).pillar] ? chk(data, id).pillar : '') === pk; });
        if (!mine.length) return;
        var grp = el('div', 'h-grp'), gh = el('div', 'h-grp-h'), ps = s.pillars[pk];
        add(gh, el('h3', null, pk ? PILLAR[pk].label : 'Other'), el('span', 'ds-meta', (ps && ps.score !== null ? 'Sub-score ' + ps.score + ' · ' : '') + mix(mine)));
        add(grp, gh);
        [5, 4, 3, 2, 1, 0].forEach(function (sev) {
          var rows = mine.filter(function (id) { return (chk(data, id).severity || 0) === sev; });
          if (!rows.length) return;
          add(grp, add(el('div', 'h-sub-h'), sev ? sevChip(sev) : el('span', 'h-sev', 'Severity not set'), el('span', 'ds-meta', plural(rows.length, 'check'))), checklist(rows));
        });
        box.appendChild(grp);
      });
    } else if (view.group === 'status') {
      ORDER.forEach(function (st) {
        var mine = ids.filter(function (id) { return snap.results[id].status === st; });
        if (!mine.length) return;
        var grp = el('div', 'h-grp'), gh = el('div', 'h-grp-h');
        add(gh, add(el('h3'), badge(st)), el('span', 'ds-meta', plural(mine.length, 'check') + ' · ' + STATUS[st].means)); add(grp, gh, checklist(mine));
        box.appendChild(grp);
      });
    } else add(box, add(el('div', 'h-grp'), checklist(ids)));
  }

  function render(data) {
    $('intro').hidden = true; $('results').hidden = false;
    // open the check that loses the most points the first time, so its full insight is one glance away
    view.open = {}; view.all = false; $('expand').textContent = 'Expand all';
    if (data.score.reason_codes.length) view.open[data.score.reason_codes[0]] = true;
    simOn = {};
    renderGauge(data.score); renderNextBand(data.score); renderFacts(data); renderInsights(data); renderFactors(data); renderSim(data); renderNBF(data);
    renderGame(data); renderPillars(data); renderNotTested(data); renderFrameworks(data); renderTrend(data); renderMoved(data); renderChecks(data);

  }

  /* ---------- run (chunked: plan, batches until none remain, then a light scoring call; health/server.mjs) ---------- */
  function fail(msg) { var e = new Error(msg); e.shown = true; return e; }
  // errs: the words for a failed call that is not a run ({status: text, other: text, none: text}).
  function post(path, body, errs) {
    return fetch(path, { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        if (r.ok) return r.json();
        if (errs && r.status !== 401) throw fail(errs[r.status] || errs.other + ' (HTTP ' + r.status + ').');
        throw fail(r.status === 401 ? 'Your Workday sign-in has expired. Reload the page to sign in again.'
          : r.status === 429 ? 'Too many runs in the last few minutes. Wait a little and try again.'
          : r.status === 409 ? 'The run took too long and expired. Press Run checks to start again.'
          : 'The run failed (HTTP ' + r.status + ').');
      }, function () { throw fail(errs ? errs.none : 'The run failed: no answer from the server.'); });
  }
  function run() {
    $('run').disabled = true; setStatus('Starting a run against your tenant.');
    var hist = loadHist(), plan = null, results = {}, calls = 0, answered = 0, unauthorized = 0, packOf = {};
    $('runcard').hidden = false; $('runtitle').textContent = 'Starting'; $('runsub').textContent = 'Asking the server for the list of checks.';
    $('pbar').replaceChildren(); $('steps').replaceChildren(); $('tally').replaceChildren();
    function progress(nowPack) {
      var done = Object.keys(results).length, total = plan.checks.length || 1, bar = $('pbar');
      bar.replaceChildren(); bar.appendChild(meterBar(done / total * 100, '1', done + ' of ' + total + ' checks done'));
      bar.setAttribute('aria-valuemax', total); bar.setAttribute('aria-valuenow', done);
      $('runtitle').textContent = done >= plan.checks.length ? 'Scoring' : 'Running checks';
      $('runsub').textContent = done + ' of ' + plan.checks.length + ' checks done · ' + plural(calls, 'read call') + ' to Workday so far';
      var st = $('steps'); st.replaceChildren();
      plan.packs.forEach(function (pk, i) {
        var mine = pk.checks.filter(function (id) { return packOf[id] === pk.title; }), got = mine.filter(function (id) { return results[id]; }).length;
        var state = got >= mine.length ? 'done' : pk.title === nowPack ? 'now' : '', li = el('li', state);
        add(li, el('span', 'h-dot', state === 'done' ? '✓' : i + 1), el('span', null, pk.title), el('span', 'h-muted', got + '/' + mine.length + (state === 'done' ? ' done' : state === 'now' ? ' running' : ' waiting')));
        st.appendChild(li);
      });
      var n = { red: 0, amber: 0, green: 0, error: 0, skipped: 0 }, tl = $('tally'); tl.replaceChildren();
      Object.keys(results).forEach(function (id) { if (n[results[id].status] !== undefined) n[results[id].status]++; });
      ORDER.forEach(function (s) { if (n[s]) tl.appendChild(badge(s, n[s])); });
    }
    function step(ids) {
      if (!ids.length) return null;
      progress(packOf[ids[0]]);
      setStatus('Running checks: ' + Object.keys(results).length + ' of ' + plan.checks.length + ' done, now ' + (packOf[ids[0]] || 'checks') + '.');
      return post(HB + '/health/run', { run: plan.run, checks: ids }).then(function (b) {
        Object.keys(b.results).forEach(function (id) { results[id] = b.results[id]; });
        calls += b.calls; answered += b.answered; unauthorized += b.unauthorized_calls;
        if (!Array.isArray(b.remaining) || b.remaining.length >= ids.length) throw fail('The run failed: a batch made no progress.');
        return step(b.remaining);
      });
    }
    post(HB + '/health/run', {})
      .then(function (p) {
        plan = p;
        p.packs.forEach(function (pk) { pk.checks.forEach(function (id) { if (!packOf[id]) packOf[id] = pk.title; }); });
        return step(p.checks.slice());
      })
      .then(function () {
        progress(null);
        // Workday says 401 both for an expired sign-in and for a resource outside the client's scopes: if nothing at
        // all answered in the whole run, treat it as an expired sign-in and clear the session.
        if (unauthorized > 0 && answered === 0) {
          fetch(HB + '/health/signout', { method: 'POST', credentials: 'same-origin' }).catch(function () {});
          throw fail('Your Workday sign-in has expired. Reload the page to sign in again.');
        }
        setStatus('Scoring ' + Object.keys(results).length + ' checks.');
        var ordered = {};
        plan.checks.forEach(function (id) { if (results[id]) ordered[id] = results[id]; });
        return post(HB + '/health/score', { run: plan.run, results: statusOnly({ results: ordered }, true).results, history: hist.map(function (h) { return statusOnly(h); }) })
          .then(function (sc) {
            var snap = {};
            Object.keys(sc.meta).forEach(function (k) { snap[k] = sc.meta[k]; });
            snap.results = ordered; // same snapshot shape as a one-request run: meta fields, then results
            var data = derive({ snapshot: snap, score: sc.score, moved: sc.moved, trend: sc.trend || [], checks: sc.checks || {}, sim: sc.sim, calls: calls }, hist);
            last = data; hist.push(snap); saveHist(hist);
            render(data); $('dl').disabled = false; $('imp').disabled = false;
            setStatus('Done: ' + Object.keys(snap.results).length + ' checks, ' + calls + ' read calls. ' + loadHist().length + ' snapshot(s) kept in this browser.'
              + (data.fresh && data.fresh.length ? ' New: ' + data.fresh.slice(0, 3).join(', ') + (data.fresh.length > 3 ? ' and ' + (data.fresh.length - 3) + ' more badges.' : '.') : ''));
          });
      })
      .catch(function (e) { setStatus(e && e.shown ? e.message : 'The run failed.'); })
      .then(function () { $('run').disabled = false; $('runcard').hidden = true; });
  }

  $('run').addEventListener('click', run);
  $('dl').addEventListener('click', function () {
    if (!last) return;
    var blob = new Blob([JSON.stringify({ snapshot: last.snapshot, score: last.score, moved: last.moved, trend: last.trend }, null, 1)], { type: 'application/json' });
    var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'tenant-health-' + last.snapshot.run_id + '.json';
    document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  });
  function introHist() { var n = loadHist().length; $('introhist').textContent = n ? plural(n, 'earlier snapshot') + ' kept in this browser. Run the checks to see today\'s score, the trend and what moved.' : 'Press Run checks. It reads your tenant with read-only calls, takes about a minute, and keeps the snapshot in this browser only.'; }
  $('clear').addEventListener('click', function () {
    try { localStorage.removeItem(KEY); localStorage.removeItem(PKEY); } catch (e) {}
    setStatus('History cleared in this browser: snapshots, streaks and badges.'); introHist();
  });
  $('simtop').addEventListener('click', function () { if (last && last.simOk) simSet(last, fixes(last).slice(0, 3).map(function (f) { return f.id; })); });
  $('simclear').addEventListener('click', function () { if (last) simSet(last, []); });
  // Importing runs: only the fields the score needs are read out of the file here, so nothing else in it is sent on,
  // and only the newest MAX runs by extract time go to the server (it keeps no more). Returns {rows, skipped, older}.
  function trim(x) {
    if (!x || typeof x !== 'object') return null;
    var rows = Array.isArray(x) ? x : Array.isArray(x.snapshots) ? x.snapshots : Array.isArray(x.history) ? x.history
      : x.snapshot && x.snapshot.results ? [x.snapshot] : x.results ? [x] : null;
    if (!rows) return null;
    var dated = [];
    rows.forEach(function (r, i) {
      if (!r || typeof r !== 'object' || !r.results || typeof r.results !== 'object') return;
      var t = typeof r.extracted_at === 'string' ? Date.parse(r.extracted_at) : NaN;
      if (isFinite(t)) dated.push([t, i, r]);
    });
    dated.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    var keep = dated.slice(-MAX);
    return { skipped: rows.length - dated.length, older: dated.length - keep.length, rows: keep.map(function (d) {
      var r = d[2], o = { results: {} };
      ['run_id', 'extracted_at', 'catalogue_version', 'scoring_version'].forEach(function (k) { if (typeof r[k] === 'string') o[k] = r[k]; });
      if (r.parameter_set && typeof r.parameter_set === 'object') o.parameter_set = r.parameter_set;
      Object.keys(r.results).slice(0, 500).forEach(function (id) { var v = r.results[id]; if (v && typeof v === 'object' && typeof v.status === 'string') o.results[id] = { status: v.status }; });
      return o;
    }) };
  }
  var IMPORT_ERR = {
    400: 'The server could not read that file as snapshots. It needs a run with {run_id, extracted_at, results: {check id: {status}}}, a list of them, or {snapshots: [...]}.',
    413: 'That file is too large to import in one go. Split it into fewer runs and try again.',
    429: 'Too many requests in the last few minutes. Wait a little, then choose the file again.',
    other: 'The import failed', none: 'The import failed: no answer from the server.'
  };
  $('imp').addEventListener('change', function () {
    var f = $('imp').files && $('imp').files[0], cut = null;
    $('impnote').textContent = '';
    if (!f || !last) return;
    if (f.size > 4000000) { $('impnote').textContent = 'That file is too large to read here.'; return; }
    f.text().then(function (t) {
      cut = trim(JSON.parse(t));
      if (!cut) throw new Error('shape');
      // today's run goes along even when the browser no longer holds it (history cleared, or storage blocked)
      var mine = loadHist().map(function (h) { return statusOnly(h); });
      if (!mine.some(function (h) { return h.run_id === last.snapshot.run_id; })) mine.push(statusOnly(last.snapshot));
      return post(HB + '/health/score', { 'import': cut.rows, history: mine.slice(-MAX) }, IMPORT_ERR);
    }).then(function (r) {
      saveHist(r.history);
      last.trend = r.trend || [];
      last.snaps = r.history.filter(function (h) { return h.run_id !== last.snapshot.run_id; }).concat([last.snapshot]);
      renderTrend(last); renderGame(last);
      var ignored = r.dropped + cut.skipped, older = (r.trimmed || 0) + cut.older;
      $('impnote').textContent = plural(r.imported, 'run') + ' read' + (ignored ? ', ' + plural(ignored, 'entry', 'entries') + ' ignored (not a run, or no ISO extract time)' : '')
        + (older ? ', ' + plural(older, 'older run') + ' left out to stay inside the ' + MAX + ' this page keeps' : '')
        + (r.local_dropped ? ', ' + plural(r.local_dropped, 'damaged run') + ' already in this browser dropped' : '') + '. '
        + plural(r.history.length, 'run') + ' kept here now. Today\'s score is unchanged: the next run will take the imported runs into account.';
      setStatus('Imported ' + plural(r.imported, 'run') + ' into this browser\'s history.');
    }).catch(function (e) {
      $('impnote').textContent = e && e.shown ? e.message : 'That file is not a snapshot file. It needs a run with {run_id, extracted_at, results: {check id: {status}}}, a list of them, or {snapshots: [...]}.';
    }).then(function () { $('imp').value = ''; });
  });
  ['fq', 'fpillar', 'fgroup', 'fsort'].forEach(function (id) {
    $(id).addEventListener(id === 'fq' ? 'input' : 'change', function () {
      view.q = String($('fq').value || '').trim(); view.pillar = $('fpillar').value || ''; view.group = $('fgroup').value || 'pillar'; view.sort = $('fsort').value || 'impact';
      if (last) renderChecks(last);
    });
  });
  $('expand').addEventListener('click', function () {
    if (!last) return;
    view.all = !view.all; view.open = {};
    if (view.all) Object.keys(last.snapshot.results).forEach(function (id) { view.open[id] = true; });
    $('expand').textContent = view.all ? 'Collapse all' : 'Expand all';
    renderChecks(last);
  });
  var rt = null;
  if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('resize', function () { clearTimeout(rt); rt = setTimeout(function () { if (last) renderTrend(last); }, 150); });
  introHist();
  setStatus('Press Run checks to read your tenant now.');
})();
`.replace('__PILLAR__', () => JSON.stringify(PILLAR)).replace('__GEO__', () => JSON.stringify(GEO)).replace('__DSNODES__', () => DS_NODES).replace('__SIM__', () => SIM_SRC);

// The page's earlier theme choice (its own key) carries over to the design system's, once.
const THEME_MOVE = `try{var o=localStorage.getItem('wdmap-health-theme');if(o){if((o==='light'||o==='dark')&&!localStorage.getItem('ds-theme'))localStorage.setItem('ds-theme',o);localStorage.removeItem('wdmap-health-theme');}}catch(e){}`;
// ui.js (theme toggle, tooltips), the DOM builders and the CSS go inline as they are, so none may close its block early.
if (/<\/script|<!--/i.test(uiJs + SCRIPT) || /<\/style|<!--/i.test(css + PAGE_CSS)) throw new Error('design system code would break out of the inline script or style');

const MARK = '__NONCE__';
const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Tenant health</title>
<style nonce="${MARK}">${css}
${PAGE_CSS}</style></head>${BODY}
<script nonce="${MARK}">${THEME_MOVE}
${uiJs}
${SCRIPT}</script></body></html>`.split(MARK);

export function pageHtml(nonce, prefix = '') {
  const page = PAGE.join(nonce);
  return prefix ? page.replaceAll('action="/health/signout"', `action="${prefix}/health/signout"`) : page;
}
