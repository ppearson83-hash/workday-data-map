// HTML for the signed-in Tenant health page. One inline script and one style block, both under the response's CSP
// nonce (no style="" attributes: the script sets sizes through the CSSOM, which the CSP allows). Data is rendered with
// textContent only. History stays in this browser (localStorage, best effort). No fs, no environment, no CDN: the
// page is assembled once when the module loads, so a request only splices the nonce in (Workers: ~10 ms CPU).
// All drawing (gauge, trend, bars, insights) happens in the browser from the /health/score answer.
const DARK = `--bg:#141413;--panel:#1d1d1b;--panel2:#242422;--ink:#ecebe6;--muted:#a5a49d;--line:#33322e;--accent:#7aa7e0;--accent-soft:#1c2738;--on-accent:#10161f;--track:#2c2b28;
--green:#6fd09a;--green-bg:#16301f;--green-f:#3fae75;--amber:#f0bb5c;--amber-bg:#392b10;--amber-f:#d9a033;--red:#f58b7e;--red-bg:#3f1f1b;--red-f:#e0685c;--grey:#a5a49d;--grey-bg:#2c2b28;--grey-f:#6f6e68;
--b1:#e0605c;--b2:#ee9550;--b3:#e6c044;--b4:#4fc0a0;--b5:#2a9d88;--gain:#6ea5ea;--loss:#ec7b66;--shadow:0 1px 2px rgba(0,0,0,.4)`;

const CSS = String.raw`
:root{--bg:#f6f6f3;--panel:#fff;--panel2:#fafaf8;--ink:#1b1b19;--muted:#5f5f5a;--line:#e3e2dc;--accent:#2f5d9e;--accent-soft:#e9f0fa;--on-accent:#fff;--track:#ecebe6;
--green:#1c7044;--green-bg:#e2f3e9;--green-f:#2e9d63;--amber:#855600;--amber-bg:#fbeed0;--amber-f:#e0a020;--red:#b3261e;--red-bg:#fbe6e3;--red-f:#d64a3f;--grey:#5f5f5a;--grey-bg:#ecebe6;--grey-f:#a9a8a1;
--b1:#d64a4a;--b2:#ec8b3c;--b3:#e3b62a;--b4:#3fae8f;--b5:#17806f;--gain:#2f6fc0;--loss:#d2553f;--shadow:0 1px 2px rgba(20,20,18,.06);
--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){__DARK__}}
:root[data-theme="dark"]{__DARK__}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
main{max-width:1120px;margin:0 auto;padding:24px 16px 72px}
.stack>*+*{margin-top:16px}
[hidden]{display:none!important}
h1{font-size:1.4rem;margin:0;letter-spacing:-.01em}
h2{font-size:1.05rem;margin:0 0 4px;letter-spacing:-.005em}
h3{font-size:.95rem;margin:0}
p{margin:0}
.muted{color:var(--muted)}.small{font-size:.85rem}.tiny{font-size:.78rem}
.code{font-family:var(--mono);font-size:.82rem}
.lede{color:var(--muted);font-size:.88rem;margin-bottom:12px}
.eyebrow{font-size:.72rem;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--muted)}
header{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
.actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.actions form{margin:0}
button,select,input{font:inherit;color:var(--ink)}
button{border:1px solid var(--line);background:var(--panel);border-radius:8px;padding:6px 12px;cursor:pointer}
button:hover:not(:disabled){border-color:var(--muted)}
button.primary{background:var(--accent);border-color:var(--accent);color:var(--on-accent);font-weight:600}
button:disabled{opacity:.5;cursor:default}
button:focus-visible,select:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
select,input[type=search]{border:1px solid var(--line);background:var(--panel);border-radius:8px;padding:6px 10px;min-width:0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0;box-shadow:var(--shadow)}
.grid2{display:grid;grid-template-columns:minmax(0,340px) minmax(0,1fr);gap:16px}
.cols2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.cols3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
@media (max-width:860px){.grid2,.cols2,.cols3{grid-template-columns:minmax(0,1fr)}}
#status{min-height:1.5em}

/* run progress */
.pbar{height:10px;background:var(--track);border-radius:5px;overflow:hidden;margin:10px 0 6px}
.pbar>i{display:block;height:100%;width:0;background:var(--accent);border-radius:5px;transition:width .3s ease}
.steps{list-style:none;margin:12px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
.steps li{display:flex;gap:8px;align-items:center;border:1px solid var(--line);border-radius:10px;padding:6px 10px;font-size:.85rem;background:var(--panel2)}
.steps .dot{width:18px;height:18px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-size:.7rem;font-weight:700;background:var(--track);color:var(--muted);flex:none}
.steps li.done .dot{background:var(--green-bg);color:var(--green)}
.steps li.now{border-color:var(--accent)}.steps li.now .dot{background:var(--accent);color:var(--on-accent);animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{50%{opacity:.45}}
@media (prefers-reduced-motion:reduce){.steps li.now .dot{animation:none}.pbar>i{transition:none}}
.tally{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.empty{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px}
@media (max-width:700px){.empty{grid-template-columns:minmax(0,1fr)}}
.empty>div{border:1px solid var(--line);border-radius:10px;padding:12px;background:var(--panel2)}

/* status, severity */
.pill{display:inline-flex;align-items:center;gap:5px;padding:1px 9px 1px 7px;border-radius:999px;font-size:.78rem;font-weight:650;white-space:nowrap;border:1px solid transparent}
.pill b{font-weight:800;font-size:.72rem}
.s-green{background:var(--green-bg);color:var(--green)}.s-amber{background:var(--amber-bg);color:var(--amber)}.s-red{background:var(--red-bg);color:var(--red)}
.s-error,.s-skipped{background:var(--grey-bg);color:var(--grey)}.s-error{border-style:dashed;border-color:var(--grey-f)}
.sev{display:inline-flex;align-items:center;gap:5px;font-size:.78rem;font-weight:600;color:var(--muted);white-space:nowrap}
.sev i{display:inline-flex;gap:2px}.sev i u{width:5px;height:11px;border-radius:2px;background:var(--track);text-decoration:none}
.sev i u.on{background:var(--muted)}.sev.hi{color:var(--red)}.sev.hi i u.on{background:var(--red-f)}

/* gauge */
.gauge{display:block;margin:0 auto;width:300px;max-width:100%;height:auto}
.gauge text{font-family:inherit}
.g-num{font-size:46px;font-weight:700;fill:var(--ink);letter-spacing:-1px}
.g-band{font-size:15px;font-weight:650;fill:var(--ink)}
.g-tick{font-size:10px;fill:var(--muted)}
.g-seg{fill:none;stroke-width:18}.g-seg.dim{opacity:.28}
.g-ptr{fill:var(--ink)}.g-ghost{fill:none;stroke:var(--muted);stroke-width:1.5;stroke-dasharray:3 2}
.g-cap{stroke:var(--ink);stroke-width:2;stroke-dasharray:3 2}
.k1{stroke:var(--b1)}.k2{stroke:var(--b2)}.k3{stroke:var(--b3)}.k4{stroke:var(--b4)}.k5{stroke:var(--b5)}
.f1{fill:var(--b1)}.f2{fill:var(--b2)}.f3{fill:var(--b3)}.f4{fill:var(--b4)}.f5{fill:var(--b5)}
.bg1{background:var(--b1)}.bg2{background:var(--b2)}.bg3{background:var(--b3)}.bg4{background:var(--b4)}.bg5{background:var(--b5)}
.bands{list-style:none;margin:10px 0 0;padding:0;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:4px;text-align:center}
.bands li{font-size:.7rem;color:var(--muted);line-height:1.25;padding-top:7px;position:relative}
.bands li i{position:absolute;top:0;left:0;right:0;height:4px;border-radius:2px;opacity:.35}
.bands li.on{color:var(--ink);font-weight:700}.bands li.on i{opacity:1}
.facts{margin-top:14px;border-top:1px solid var(--line)}
.kv{display:flex;justify-content:space-between;gap:12px;padding:5px 0;border-bottom:1px solid var(--line);font-size:.85rem}
.kv:last-child{border:0}.kv span:last-child{text-align:right;overflow-wrap:anywhere}

/* insights */
.headline{font-size:1.12rem;font-weight:600;line-height:1.4;letter-spacing:-.005em;margin:2px 0 16px}
#gaugenote{margin-top:10px}
.together{margin-top:4px;padding-top:12px;border-top:1px solid var(--line)}
.risk{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--panel2);border-left-width:4px}
.risk.st-red{border-left-color:var(--red-f)}.risk.st-amber{border-left-color:var(--amber-f)}
.risk+.risk{margin-top:10px}
.risk-top{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center}
.risk-title{font-weight:650;margin:6px 0 2px}
.pts{margin-left:auto;font-variant-numeric:tabular-nums;font-weight:700;white-space:nowrap}
.pts.loss{color:var(--red)}.pts.gain{color:var(--green)}
.why{margin-top:6px}.why b,.lab{font-size:.72rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);display:block}
.generic{font-style:italic}
.fix{display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 12px;padding:12px 0;border-top:1px solid var(--line)}
.fix:first-of-type{border-top:0;padding-top:4px}
.fix .n{width:28px;height:28px;border-radius:50%;background:var(--accent-soft);color:var(--accent);font-weight:700;display:flex;align-items:center;justify-content:center}
.fix .gainbig{font-size:1.25rem;font-weight:700;color:var(--green);font-variant-numeric:tabular-nums;white-space:nowrap}
.fix .gainbig small{font-size:.72rem;font-weight:600;color:var(--muted);margin-left:5px}
.fix-head{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;justify-content:space-between}
.callout{border-radius:10px;padding:10px 12px;background:var(--panel2);border:1px solid var(--line);border-left:4px solid var(--amber-f)}
.callout.ok{border-left-color:var(--green-f)}.callout.info{border-left-color:var(--accent)}
.capline{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:8px 0}
.capline .big{font-size:1.6rem;font-weight:700;font-variant-numeric:tabular-nums}
.capline .was{color:var(--muted);text-decoration:line-through;font-size:1.1rem}
.meter{position:relative;height:12px;background:var(--track);border-radius:6px;margin:22px 0 8px}
.meter>i{display:block;height:100%;border-radius:6px;background:var(--accent)}
.meter>i.low{background:var(--amber-f)}
.meter>u{position:absolute;top:-5px;bottom:-5px;width:2px;background:var(--ink);text-decoration:none}
.meter>span{position:absolute;top:-21px;font-size:.72rem;color:var(--muted);transform:translateX(-50%);white-space:nowrap}
ul.plain{margin:6px 0 0;padding-left:18px}ul.plain li{margin:2px 0;overflow-wrap:anywhere}

/* pillars */
.pillar .num{font-size:1.9rem;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums;line-height:1.1}
.scale{position:relative;height:8px;border-radius:4px;display:flex;gap:2px;margin:12px 0 4px}
.scale>i{display:block;height:100%;border-radius:2px;opacity:.4}
.scale>u{position:absolute;top:-4px;width:4px;height:16px;border-radius:2px;background:var(--ink);transform:translateX(-50%);box-shadow:0 0 0 2px var(--panel);text-decoration:none}
.mix{display:flex;height:10px;gap:2px;border-radius:5px;overflow:hidden;margin:12px 0 6px;background:var(--track)}
.mix>i{display:block;height:100%}
.m-green{background:var(--green-f)}.m-amber{background:var(--amber-f)}.m-red{background:var(--red-f)}.m-error,.m-skipped{background:var(--grey-f)}
.legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:.78rem;color:var(--muted)}
.legend span{display:inline-flex;align-items:center;gap:5px;min-width:0}
.legend i{width:9px;height:9px;border-radius:2px;display:inline-block;flex:none}

/* trend */
.chart{position:relative}
.chart svg{display:block;width:100%;height:auto;overflow:visible}
.chart text{font-family:inherit;font-size:10.5px;fill:var(--muted)}
.t-band{opacity:.13}.t-grid{stroke:var(--line);stroke-width:1}
.t-line{fill:none;stroke:var(--accent);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.t-dot{fill:var(--accent);stroke:var(--panel);stroke-width:2}
.t-rest{fill:var(--panel);stroke:var(--accent);stroke-width:2}
.t-null{fill:var(--panel);stroke:var(--muted);stroke-width:1.5;stroke-dasharray:2 2}
.t-cross{stroke:var(--muted);stroke-width:1;stroke-dasharray:3 3}
.chart text.t-last{font-size:12px;font-weight:700;fill:var(--ink)}
.tip{position:absolute;top:0;left:0;pointer-events:none;background:var(--ink);color:var(--bg);border-radius:8px;padding:7px 10px;font-size:.78rem;line-height:1.4;max-width:230px;z-index:2;box-shadow:0 4px 14px rgba(0,0,0,.25)}
.tip b{display:block;font-size:.9rem}
.legend i.key{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--accent);flex:none}
.legend i.key.rest{border-radius:1px;transform:rotate(45deg) scale(.85);background:var(--panel);border:2px solid var(--accent)}
.legend i.key.null{background:var(--panel);border:1.5px dashed var(--muted)}
details>summary{cursor:pointer;color:var(--muted);font-size:.85rem;margin-top:10px}
.tablewrap{overflow-x:auto;margin-top:8px}
table{width:100%;border-collapse:collapse;font-size:.85rem}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}

/* what moved */
.mv{display:grid;grid-template-columns:minmax(0,1fr) minmax(90px,150px) 52px;gap:4px 12px;align-items:center;padding:9px 0;border-top:1px solid var(--line)}
.mv-name{min-width:0}.mv-name .t{font-weight:600;overflow-wrap:anywhere}
.mv-st{display:flex;flex-wrap:wrap;gap:4px;align-items:center;margin-top:3px}
.dv{position:relative;height:14px}
.dv:before{content:"";position:absolute;left:50%;top:-3px;bottom:-3px;width:1px;background:var(--muted)}
.dv>i{position:absolute;top:0;bottom:0;border-radius:3px;min-width:2px}
.dv>i.up{left:50%;background:var(--gain);margin-left:1px}.dv>i.down{right:50%;background:var(--loss);margin-right:1px}
.mv-val{text-align:right;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
@media (max-width:520px){.mv{grid-template-columns:minmax(0,1fr) 52px}.mv-name{grid-column:1/-1}}

/* drill-down */
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}
.toolbar input[type=search]{flex:1 1 180px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{border-radius:999px;padding:3px 10px;font-size:.82rem;display:inline-flex;gap:6px;align-items:center;background:var(--panel)}
.chip[aria-pressed="true"]{border-color:var(--accent);background:var(--accent-soft);color:var(--accent);font-weight:600}
.chip .c{font-variant-numeric:tabular-nums;color:var(--muted);font-weight:500}
.grp{margin-top:18px}
.grp-h{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;justify-content:space-between;padding-bottom:6px;border-bottom:2px solid var(--line)}
.sub-h{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0 6px}
.row{border:1px solid var(--line);border-radius:10px;background:var(--panel);margin-top:6px;overflow:hidden}
.row.open{border-color:var(--muted)}
.rowhead{display:grid;grid-template-columns:86px minmax(0,1fr) auto auto 18px;gap:4px 12px;align-items:center;width:100%;text-align:left;border:0;border-radius:0;background:none;padding:10px 12px}
.rowhead:hover{background:var(--panel2)}
.rowhead .t{font-weight:600;overflow-wrap:anywhere}
.rowhead .m{font-variant-numeric:tabular-nums;white-space:nowrap;text-align:right;font-size:.85rem}
.rowhead .chev{color:var(--muted);transition:transform .15s}.row.open .chev{transform:rotate(90deg)}
@media (max-width:640px){.rowhead{grid-template-columns:auto minmax(0,1fr) 18px}.rowhead .nm{grid-column:1/-1;grid-row:2}.rowhead .m{text-align:left}.rowhead .m.p{grid-column:1/-1;grid-row:3}.rowhead .chev{grid-column:3;grid-row:1}.rowhead .m.x{grid-column:2;grid-row:1}}
.rowbody{padding:4px 14px 16px;border-top:1px solid var(--line);background:var(--panel2)}
.lead{border-left:4px solid var(--accent);padding:2px 0 2px 12px;margin:12px 0}
.lead p{font-size:1rem}
.dgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px 24px;margin-top:12px}
@media (max-width:640px){.dgrid{grid-template-columns:minmax(0,1fr)}}
.dgrid>div{min-width:0;overflow-wrap:anywhere}.dgrid .wide{grid-column:1/-1}
.tbar{position:relative;height:12px;border-radius:6px;display:flex;gap:2px;margin:18px 0 8px}
.tbar>i{display:block;height:100%;min-width:4px}.tbar>i:first-child{border-radius:6px 0 0 6px}.tbar>i:last-of-type{border-radius:0 6px 6px 0}
.tbar>u{position:absolute;top:-6px;width:4px;height:24px;border-radius:2px;background:var(--ink);transform:translateX(-50%);box-shadow:0 0 0 2px var(--panel2);text-decoration:none}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:2px}
.tag{border:1px solid var(--line);border-radius:6px;padding:0 7px;font-size:.78rem;color:var(--muted);background:var(--panel)}
footer{color:var(--muted);font-size:.8rem;margin-top:24px}
@media print{.actions,.toolbar,#runcard{display:none}body{background:#fff}.card{box-shadow:none;break-inside:avoid}}
`.split('__DARK__').join(DARK);

const BODY = String.raw`
<body><main class="stack">
<header><div><h1>Tenant health</h1><div class="muted small">Private to your Workday sign-in. Read-only checks; snapshots stay in this browser.</div></div>
<div class="actions"><button id="run" class="primary">Run checks</button><button id="dl" disabled>Download snapshot JSON</button><button id="clear">Clear history</button>
<button id="theme" aria-label="Colour theme">Theme: auto</button>
<form method="post" action="/health/signout"><button type="submit">Sign out</button></form></div></header>
<div id="status" class="muted" role="status" aria-live="polite"></div>

<section class="card" id="runcard" hidden aria-label="Run progress">
 <div class="eyebrow">Reading your tenant</div>
 <h2 id="runtitle">Starting</h2>
 <div class="pbar" id="pbar" role="progressbar" aria-label="Checks done" aria-valuemin="0" aria-valuemax="1" aria-valuenow="0"><i id="pfill"></i></div>
 <div class="small muted" id="runsub"></div>
 <ol class="steps" id="steps"></ol>
 <div class="tally" id="tally"></div>
</section>

<section class="card" id="intro">
 <div class="eyebrow">What you get</div>
 <h2>A credit-style score for your tenant, and what to do about it</h2>
 <p class="muted small" id="introhist"></p>
 <div class="empty">
  <div><h3>Score, 300 to 850</h3><p class="small muted">One number in five bands, with a sub-score for configuration, data and integrations.</p></div>
  <div><h3>Why each result matters</h3><p class="small muted">Top risks, the three fixes worth the most points, and plain words on caps and coverage.</p></div>
  <div><h3>Every check, explained</h3><p class="small muted">Open any check for its result against thresholds, the business risk, who is affected and the next step.</p></div>
 </div>
</section>

<div id="results" class="stack" hidden>
<section class="grid2">
 <div class="card" id="gaugecard">
  <div class="eyebrow">Health score</div>
  <div id="gauge"></div>
  <ul class="bands" id="bands"></ul>
  <p class="small muted" id="gaugenote"></p>
  <div id="facts" class="facts"></div>
  <p class="small muted" id="disclaimer"></p>
 </div>
 <div class="card" id="riskcard">
  <div class="eyebrow">Insights</div>
  <p class="headline" id="headline"></p>
  <h2 id="riskh">Top risks</h2>
  <p class="lede">The checks that cost this score the most points, and why each one matters to the business.</p>
  <div id="risks"></div>
 </div>
</section>

<section class="cols2">
 <div class="card"><h2>Fix first</h2><p class="lede">The three actions worth the most points on the next run.</p><div id="fixes"></div></div>
 <div class="stack">
  <div class="card"><h2>Caps, in plain words</h2><div id="capx"></div></div>
  <div class="card"><h2>Coverage, in plain words</h2><div id="covx"></div></div>
 </div>
</section>

<section><div class="cols3" id="pillars"></div></section>

<section class="cols2">
 <div class="card" id="ntcard"><h2>What was not tested</h2><p class="lede">A check that did not run is not a pass. These checks are outside the score.</p><div id="nottested"></div></div>
 <div class="card" id="fwcard"><h2>By framework</h2><p class="lede">How the checks a pack can run came out in this run, by the framework they give evidence for.</p><div id="frameworks"></div></div>
</section>

<section class="cols2">
 <div class="card"><h2>Trend</h2><p class="lede">Score of each snapshot kept in this browser, scored under today's catalogue.</p>
  <div class="chart" id="trend"></div><div class="legend" id="trendkey"></div><div id="trendtable"></div></div>
 <div class="card" id="movedcard"><h2>What moved since the last run</h2><p class="lede" id="movedlede"></p><div id="moved"></div></div>
</section>

<section class="card" id="checkscard">
 <h2>All checks</h2>
 <p class="lede">Grouped by pillar and severity. Open a check to see its result against the thresholds, why it matters and what to do next.</p>
 <div class="toolbar">
  <input type="search" id="fq" placeholder="Search checks" aria-label="Search checks">
  <select id="fpillar" aria-label="Pillar"><option value="">All pillars</option><option value="config">Configuration</option><option value="data">Data</option><option value="integration">Integration</option></select>
  <select id="fgroup" aria-label="Group by"><option value="pillar">Group: pillar and severity</option><option value="status">Group: status</option><option value="none">No grouping</option></select>
  <select id="fsort" aria-label="Sort by"><option value="impact">Sort: points lost</option><option value="severity">Sort: severity</option><option value="status">Sort: status</option><option value="id">Sort: check id</option></select>
  <button id="expand">Expand all</button>
 </div>
 <div class="chips" id="fstatus" role="group" aria-label="Filter by status"></div>
 <div class="small muted" id="fcount" role="status"></div>
 <div id="rows"></div>
 <p class="muted small" id="checksnote">Error and skipped checks are not scored; they lower coverage, and a severity-5 check that was not tested caps the score at 669. Evidence is kept as hashed ids only.</p>
</section>
</div>
<footer>Scores run from 300 to 850. Poor 300 to 579, Fair 580 to 669, Good 670 to 739, Very good 740 to 799, Exceptional 800 to 850. Nothing on this page is stored on the server. The score is a diagnostic of the checks that ran. It is not an audit opinion.</footer>
</main>`;

const SCRIPT = String.raw`
(function () {
  'use strict';
  var KEY = 'wdmap-health-history', THEME = 'wdmap-health-theme', MAX = 12, last = null;
  var SVGNS = 'http://www.w3.org/2000/svg';
  var view = { q: '', pillar: '', group: 'pillar', sort: 'impact', status: {}, open: {}, all: false };
  var BANDS = [[300, 580, 'Poor'], [580, 670, 'Fair'], [670, 740, 'Good'], [740, 800, 'Very good'], [800, 850, 'Exceptional']];
  var PILLARS = ['config', 'data', 'integration'];
  var PILLAR = {
    config: { label: 'Configuration', weight: 40, why: 'Configuration checks look at who can do what: security groups, approvals on business processes and tenant set-up. A failure here usually means a control is missing, so every transaction that relies on it is exposed.' },
    data: { label: 'Data', weight: 35, why: 'Data checks look at the records themselves: transactions, workers, suppliers and ledgers. A failure here means reports, pay or postings may already be wrong and need correcting.' },
    integration: { label: 'Integration', weight: 25, why: 'Integration checks look at the feeds in and out of Workday. A failure here means another system may be working from late, partial or wrong data.' }
  };
  var SEV = { 5: 'Critical', 4: 'High', 3: 'Medium', 2: 'Low', 1: 'Minor' };
  var SEV_WHY = {
    5: 'It is a severity 5 check: the kind of failure an auditor reports. While it is red the whole score is capped.',
    4: 'It is a severity 4 check: a failure is likely to cause a finding or a material error if left open.',
    3: 'It is a severity 3 check: a failure causes rework and weakens a control, but is rarely material on its own.',
    2: 'It is a severity 2 check: good housekeeping that keeps small problems from growing.',
    1: 'It is a severity 1 check: a hygiene item with little direct risk.'
  };
  var STATUS = {
    red: { label: 'Red', glyph: '✕', means: 'Outside the amber threshold. Earns no credit.' },
    amber: { label: 'Amber', glyph: '!', means: 'Between the green and amber thresholds. Earns half credit.' },
    green: { label: 'Green', glyph: '✓', means: 'Within the green threshold. Earns full credit.' },
    error: { label: 'Error', glyph: '?', means: 'The check could not be read, so it is not scored and lowers coverage. It is never counted as a red.' },
    skipped: { label: 'Skipped', glyph: '–', means: 'The check did not run, so it is not scored and lowers coverage.' }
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
    ValueError: 'the check definition is not valid',
    Exception: 'an unexpected error'
  };

  var $ = function (id) { return document.getElementById(id); };
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = String(text); return e; }
  function add(parent) { for (var i = 1; i < arguments.length; i++) if (arguments[i]) parent.appendChild(arguments[i]); return parent; }
  function sv(tag, attrs, text) { var e = document.createElementNS(SVGNS, tag); Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); }); if (text !== undefined) e.textContent = String(text); return e; }
  function loadHist() { try { var h = JSON.parse(localStorage.getItem(KEY) || '[]'); return Array.isArray(h) ? h.filter(function (x) { return x && typeof x === 'object' && x.results && typeof x.results === 'object'; }) : []; } catch (e) { return []; } }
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
  function pill(s) { var m = STATUS[s] || { label: s, glyph: '?' }; var p = el('span', 'pill s-' + s); add(p, el('b', null, m.glyph)); p.appendChild(document.createTextNode(m.label)); return p; }
  function sevChip(n) {
    var s = el('span', 'sev' + (n >= 4 ? ' hi' : '')), bars = el('i');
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
  function block(label, text, cls) { if (!text) return null; var d = el('div', cls || null); add(d, el('span', 'lab', label), el('p', null, text)); return d; }

  /* ---------- gauge ---------- */
  var G = { cx: 150, cy: 150, r: 112 };
  function ang(v) { return Math.PI + Math.PI * Math.max(0, Math.min(1, (v - 300) / 550)); }
  function pt(v, r) { var a = ang(v); return [G.cx + r * Math.cos(a), G.cy + r * Math.sin(a)]; }
  function arcPath(v0, v1, r, padDeg) {
    var a0 = ang(v0) + (padDeg || 0) * Math.PI / 180, a1 = ang(v1) - (padDeg || 0) * Math.PI / 180;
    return 'M ' + (G.cx + r * Math.cos(a0)).toFixed(2) + ' ' + (G.cy + r * Math.sin(a0)).toFixed(2) + ' A ' + r + ' ' + r + ' 0 0 1 ' + (G.cx + r * Math.cos(a1)).toFixed(2) + ' ' + (G.cy + r * Math.sin(a1)).toFixed(2);
  }
  function pointer(v, cls) {
    var a = ang(v), tip = [G.cx + 98 * Math.cos(a), G.cy + 98 * Math.sin(a)], bx = G.cx + 80 * Math.cos(a), by = G.cy + 80 * Math.sin(a), nx = -Math.sin(a) * 7, ny = Math.cos(a) * 7;
    return sv('polygon', { 'class': cls, points: tip[0].toFixed(1) + ',' + tip[1].toFixed(1) + ' ' + (bx + nx).toFixed(1) + ',' + (by + ny).toFixed(1) + ' ' + (bx - nx).toFixed(1) + ',' + (by - ny).toFixed(1) });
  }
  function renderGauge(s) {
    var scored = s.score !== null, shown = s.score, bi = scored ? bandOf(shown) : -1;
    var label = scored ? 'Health score ' + s.score + ' out of 850, band ' + s.band + (s.cap ? ', capped at ' + s.cap : '') : 'Not scored: coverage ' + pct(s.coverage) + ' is under 60%';
    var g = sv('svg', { 'class': 'gauge', viewBox: '0 0 300 178', role: 'img', 'aria-label': label });
    BANDS.forEach(function (b, i) { g.appendChild(sv('path', { 'class': 'g-seg k' + (i + 1) + (scored && i === bi ? '' : ' dim'), d: arcPath(b[0], b[1], G.r, 0.7) })); });
    [300, 580, 670, 740, 800, 850].forEach(function (v) {
      var p = pt(v, G.r + 20), anchor = v === 300 ? 'start' : v === 850 ? 'end' : 'middle';
      g.appendChild(sv('text', { 'class': 'g-tick', x: (v === 300 ? G.cx - G.r - 9 : v === 850 ? G.cx + G.r + 9 : p[0]).toFixed(1), y: (v === 300 || v === 850 ? G.cy + 16 : p[1] + 3).toFixed(1), 'text-anchor': anchor }, v));
    });
    if (s.cap) { var c0 = pt(s.cap, G.r - 13), c1 = pt(s.cap, G.r + 13); g.appendChild(sv('line', { 'class': 'g-cap', x1: c0[0].toFixed(1), y1: c0[1].toFixed(1), x2: c1[0].toFixed(1), y2: c1[1].toFixed(1) })); }
    if (scored) { // a run that is not scored shows its coverage, never a number or a pointer
      if (s.cap && s.uncapped > s.score) g.appendChild(pointer(s.uncapped, 'g-ghost'));
      g.appendChild(pointer(shown, 'g-ptr'));
    }
    g.appendChild(sv('text', { 'class': 'g-num', x: G.cx, y: G.cy - 14, 'text-anchor': 'middle' }, scored ? s.score : pct(s.coverage)));
    g.appendChild(sv('text', { 'class': 'g-band', x: G.cx, y: G.cy + 10, 'text-anchor': 'middle' }, scored ? s.band : 'coverage · not scored'));
    var box = $('gauge'); box.replaceChildren(); box.appendChild(g);
    var bl = $('bands'); bl.replaceChildren();
    BANDS.forEach(function (b, i) {
      var li = el('li', scored && i === bi ? 'on' : null); add(li, el('i', 'bg' + (i + 1)));
      li.appendChild(document.createTextNode(b[2])); add(li, el('div', null, b[0] + '–' + (i === 4 ? 850 : b[1] - 1)));
      if (scored && i === bi) li.setAttribute('aria-current', 'true');
      bl.appendChild(li);
    });
    $('gaugenote').textContent = !scored ? 'Coverage is ' + Math.min(59, Math.floor(s.coverage * 100)) + '% of the runnable checks, by weight. A score needs 60%, so no number is shown.'
      : s.cap && s.uncapped > s.score ? 'Dashed mark: the cap at ' + s.cap + '. Outline pointer: the uncapped score, ' + s.uncapped + '.' : '';
    $('gaugenote').hidden = !$('gaugenote').textContent;
  }

  /* ---------- insights ---------- */
  function capFor(n) { return n >= 3 ? 579 : n >= 1 ? 669 : 850; }
  // Severity-5 checks that were not tested cap the score too (at 669), whatever the reds do.
  function untested(s) { return s.not_tested_cap_by || []; }
  function capAfter(reds, unt) { return Math.min(capFor(reds), unt ? 669 : 850); }
  function capWhy(s) {
    var parts = [], u = untested(s).length;
    if (s.capped_by.length) parts.push(plural(s.capped_by.length, 'severity-5 red check'));
    if (u) parts.push(plural(u, 'severity-5 check') + ' not tested');
    return parts.join(' and ');
  }
  function losers(s) { return Object.keys(s.contributions).filter(function (id) { return s.contributions[id] < 0; }).sort(function (a, b) { return s.contributions[a] - s.contributions[b] || (a < b ? -1 : 1); }); }
  // What fixing one check would do to the score: its lost points come back and, if it is one of the severity-5 reds,
  // the cap may lift. An estimate (weights shift a little when a repeat red clears), so the page says "about".
  function fixes(data) {
    var s = data.score;
    return losers(s).map(function (id) {
      var back = -s.contributions[id], capIds = s.capped_by.filter(function (c) { return c !== id; });
      var newCap = capAfter(capIds.length, untested(s).length), unc = s.uncapped === null ? null : Math.min(850, Math.round(s.uncapped + back)), after = unc === null ? null : Math.min(unc, newCap);
      return { id: id, back: back, gain: s.score === null ? null : after - s.score, after: after, lifts: s.capped_by.indexOf(id) >= 0, newCap: newCap < 850 ? newCap : null };
    }).sort(function (a, b) { return ((b.gain || 0) - (a.gain || 0)) || ((b.lifts ? 1 : 0) - (a.lifts ? 1 : 0)) || (b.back - a.back); });
  }
  // One "top risk" insight: status, severity, points lost, why it matters and the next step.
  function riskCard(data, id) {
    var s = data.score, c = chk(data, id), r = data.snapshot.results[id] || {}, w = whyOf(c), d = el('div', 'risk st-' + r.status), t = el('div', 'risk-top');
    add(t, pill(r.status), c.severity ? sevChip(c.severity) : null, el('span', 'tag', (PILLAR[c.pillar] || {}).label || c.pillar || ''), el('span', 'pts loss', '−' + pts(s.contributions[id]) + ' pts'));
    add(d, t, el('div', 'risk-title', title(data, id)), el('div', 'code muted', id));
    var wy = el('div', 'why'); add(wy, el('b', null, w.generic ? 'Why it matters (general guidance)' : 'Why it matters'), el('p', w.generic ? 'generic small' : null, w.text)); add(d, wy);
    var nx = el('div', 'why'); add(nx, el('b', null, 'Next step'), el('p', null, nextOf(c))); add(d, nx);
    return d;
  }
  // One "fix first" action: what to do, the points it recovers and what happens to the cap.
  function fixCard(data, f, i) {
    var s = data.score, c = chk(data, f.id), r = data.snapshot.results[f.id] || {}, d = el('div', 'fix'), body = el('div'), hd = el('div', 'fix-head'), nm = el('div');
    add(nm, el('div', 't', title(data, f.id)), add(el('div', 'mv-st'), pill(r.status), el('span', 'code muted', f.id)));
    var held = f.gain !== null && f.gain < Math.round(f.back), big = el('div', 'gainbig', '+' + pts(held || f.gain === null ? f.back : f.gain) + ' pts');
    if (held || f.gain === null) add(big, el('small', null, 'uncapped'));
    add(hd, nm, big);
    add(body, hd, el('p', 'small', nextOf(c)));
    var others = s.capped_by.length - 1, unt = untested(s).length, note;
    if (f.gain === null) note = 'These points come back on the next scored run. No total is shown until coverage reaches 60%.';
    else if (f.lifts && f.gain > 0) note = (f.newCap ? 'Also moves the cap up to ' + f.newCap : 'Also clears the last severity-5 red, so the cap is lifted') + '. Score after: about ' + f.after + '.';
    else if (f.lifts && !others && unt) note = 'Clears the last severity-5 red. The total stays at ' + s.cap + ' until the ' + (unt === 1 ? 'severity-5 check that was not tested is' : unt + ' severity-5 checks that were not tested are') + ' run.';
    else if (f.lifts) note = 'Clears one of the ' + s.capped_by.length + ' severity-5 reds behind the cap. The total stays at ' + s.cap + ' until the other ' + (others === 1 ? 'one is' : others + ' are') + ' cleared too; then these points count.';
    else if (held && unt) note = 'These points count as soon as the cap lifts. Until then the total stays at ' + s.cap + ', held by ' + capWhy(s) + '.';
    else if (held) note = 'These points count as soon as the cap lifts. Until the severity-5 red' + (s.capped_by.length === 1 ? ' is' : 's are') + ' cleared the total stays at ' + s.cap + '.';
    else note = 'Score after: about ' + f.after + '.';
    add(body, el('p', 'tiny muted', note));
    add(d, el('div', 'n', i + 1), body);
    return d;
  }
  function idList(data, ids, tail) {
    var ul = el('ul', 'plain small');
    ids.forEach(function (id) { var li = el('li'); add(li, el('span', 'code', id + ' ')); li.appendChild(document.createTextNode(title(data, id) + (tail ? tail(id) : ''))); ul.appendChild(li); });
    return ul;
  }
  // Caps in plain words: what holds the score down, split into red severity-5 checks and ones that were not tested.
  function renderCaps(data, cx) {
    var s = data.score, unt = untested(s);
    if (!s.cap) {
      add(cx, add(el('div', 'callout ok'), el('p', 'small', 'No cap applies: no severity-5 check is red and none was left untested. A red one holds the score at 669 at most (three or more: 579); one that is not tested holds it at 669.')));
      return;
    }
    var line = el('div', 'capline');
    if (s.uncapped === null) add(line, el('span', 'big', s.cap), el('span', 'muted small', 'the cap that will apply once this run is scored'));
    else if (s.uncapped > s.cap) add(line, el('span', 'was', s.uncapped), el('span', 'big', s.cap), el('span', 'muted small', 'capped: ' + (s.uncapped - s.cap) + ' points held back'));
    else add(line, el('span', 'big', s.uncapped), el('span', 'muted small', 'a cap of ' + s.cap + ' applies but the score is already under it'));
    add(cx, line);
    if (s.capped_by.length) {
      add(cx, el('p', 'small', 'A severity-5 check is one an auditor would report on its own. While ' + (s.capped_by.length === 1 ? 'one is' : s.capped_by.length + ' are') + ' red, the score cannot go above ' + capFor(s.capped_by.length) + ' (the top of ' + (s.capped_by.length >= 3 ? 'Poor' : 'Fair') + '), however good everything else is. One or two reds cap at 669; three or more cap at 579.'));
      add(cx, el('p', 'small lab', 'Red severity-5 checks'), idList(data, s.capped_by));
    }
    if (unt.length) {
      add(cx, el('p', 'small', 'A severity-5 check that did not run is not a pass. While ' + (unt.length === 1 ? 'one is' : unt.length + ' are') + ' not tested, the score cannot go above 669 (the top of Fair), even when every check that ran is green.'));
      add(cx, el('p', 'small lab', 'Severity-5 checks not tested'), idList(data, unt));
    }
  }
  function reasonText(data, n) { var r = data.snapshot.results[n.check], d = r && r.detail; return n.reason + (d && REASON[d] ? ': ' + REASON[d] : ''); }
  // What was not tested: checks of this run with no result (and why), the people and payroll line, and the
  // severity-5 checks no pack can run yet, which the score does not cover at all.
  function renderNotTested(data) {
    var s = data.score, box = $('nottested'), nt = s.not_tested || [], reach = s.catalogue_reach || {}, cant = reach.top_severity_not_runnable || [];
    box.replaceChildren();
    add(box, el('p', 'small lab', 'In this run'));
    if (!nt.length) add(box, add(el('div', 'callout ok'), el('p', 'small', 'Every check a pack can run returned a result.')));
    else {
      var by = {};
      nt.forEach(function (n) { by[n.check] = n; });
      add(box, idList(data, nt.map(function (n) { return n.check; }), function (id) { return ' · severity ' + by[id].severity + ' · ' + reasonText(data, by[id]) + (by[id].caps ? ' · caps the score at 669' : ''); }));
    }
    if (s.not_run && s.not_run.line) add(box, el('p', 'small', s.not_run.line));
    add(box, el('p', 'small lab', 'Critical checks we can\'t run yet'));
    if (!cant.length) add(box, el('p', 'small muted', 'None: every severity-5 check in the catalogue can run.'));
    else {
      add(box, el('p', 'small', plural(cant.length, 'severity-5 check') + ' in the catalogue ' + (cant.length === 1 ? 'has' : 'have') + ' no automated test yet. The score does not cover ' + (cant.length === 1 ? 'it' : 'them') + ': do not read a good score as a pass on ' + (cant.length === 1 ? 'this' : 'these') + '.'));
      add(box, idList(data, cant));
    }
  }
  // Per framework: how many of the mapped checks were tested, passed, amber, failed and not tested.
  function renderFrameworks(data) {
    var box = $('frameworks'), rows = data.score.frameworks || []; box.replaceChildren();
    if (!rows.length) { add(box, el('p', 'small muted', 'No check in this run is mapped to a framework.')); return; }
    var tb = el('table'), th = el('thead'), hr = el('tr'), body = el('tbody');
    ['Framework', 'Checks', 'Tested', 'Passed', 'Amber', 'Failed', 'Not tested'].forEach(function (h, i) { hr.appendChild(el('th', i ? 'num' : null, h)); });
    rows.forEach(function (r) {
      var tr = el('tr');
      add(tr, el('td', null, r.framework), el('td', 'num', r.checks), el('td', 'num', r.tested), el('td', 'num', r.passed), el('td', 'num', r.amber), el('td', 'num', r.failed), el('td', 'num', r.not_tested));
      body.appendChild(tr);
    });
    add(th, hr); add(tb, th, body); add(box, add(el('div', 'tablewrap'), tb));
    add(box, el('p', 'tiny muted', 'A check counts under every framework it gives evidence for. Counts cover the checks a pack can run, not the whole catalogue.'));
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
    if (!s.reason_codes.length) add(rk, add(el('div', 'callout ok'), el('p', null, 'No scored check lost points in this run.')));
    s.reason_codes.forEach(function (id) { rk.appendChild(riskCard(data, id)); });

    var fb = $('fixes'); fb.replaceChildren();
    if (!top3.length) add(fb, add(el('div', 'callout ok'), el('p', null, 'Nothing to fix: every scored check is green.')));
    top3.forEach(function (f, i) { fb.appendChild(fixCard(data, f, i)); });
    if (top3.length > 1 && s.score !== null) {
      var left = s.capped_by.filter(function (c) { return !top3.some(function (f) { return f.id === c; }); });
      var unc = Math.min(850, Math.round(s.uncapped + top3.reduce(function (t, f) { return t + f.back; }, 0))), untLeft = untested(s).length, after = Math.min(unc, capAfter(left.length, untLeft));
      add(fb, el('p', 'small together', 'All ' + (top3.length === 3 ? 'three' : 'of these') + ' together: about ' + s.score + ' to ' + after + ' (' + BANDS[bandOf(after)][2] + ')' + (left.length ? ', still capped by ' + left.join(', ') + '.' : untLeft ? ', still capped until ' + plural(untLeft, 'severity-5 check') + (untLeft === 1 ? ' is' : ' are') + ' tested.' : s.cap ? ', with the cap lifted.' : '.')));
    }

    var cx = $('capx'); cx.replaceChildren();
    renderCaps(data, cx);

    var cv = $('covx'); cv.replaceChildren();
    var m = el('div', 'meter'), fill = el('i', s.coverage < 0.6 ? 'low' : null), tick = el('u'), tl = el('span', null, 'needs 60%');
    fill.style.width = Math.round(s.coverage * 100) + '%'; tick.style.left = '60%'; tl.style.left = '60%';
    m.setAttribute('role', 'img'); m.setAttribute('aria-label', 'Coverage ' + pct(s.coverage) + '; a score needs 60%');
    add(m, fill, tick, tl); add(cv, m);
    var notRun = Object.keys(snap.results).filter(function (id) { var st = snap.results[id].status; return st === 'error' || st === 'skipped'; });
    add(cv, el('p', 'small', 'Coverage is ' + pct(s.coverage) + ': the share, by weight, of the runnable checks that gave a green, amber or red result. '
      + (notRun.length ? plural(notRun.length, 'check') + ' did not return a result, so ' + (notRun.length === 1 ? 'it is' : 'they are') + ' left out of the average rather than counted as red.' : 'Every runnable check returned a result.')
      + (s.score === null ? ' Under 60% the page shows no score, because too little was measured to trust one.' : '')));
    if (notRun.length) {
      var by = {}; notRun.forEach(function (id) { var r = snap.results[id], k = STATUS[r.status].label + (r.detail ? ': ' + (REASON[r.detail] || r.detail) : ''); (by[k] = by[k] || []).push(id); });
      var ul2 = el('ul', 'plain small');
      Object.keys(by).forEach(function (k) { var li = el('li'); li.appendChild(document.createTextNode(k + ' (' + by[k].length + '): ')); add(li, el('span', 'code', by[k].join(', '))); ul2.appendChild(li); });
      add(cv, ul2);
    }
    if (s.catalogue_reach) add(cv, el('p', 'small muted', 'Separately, ' + s.catalogue_reach.runnable + ' of the ' + s.catalogue_reach.total + ' checks in the catalogue can run against a tenant today. The rest are defined but not yet automated, and do not affect coverage.'));
  }

  function kv(parent, k, v) { var d = el('div', 'kv'); add(d, el('span', 'muted', k), el('span', null, v)); parent.appendChild(d); }
  function renderFacts(data) {
    var s = data.score, snap = data.snapshot, f = $('facts'); f.replaceChildren();
    kv(f, 'Coverage', pct(s.coverage));
    kv(f, 'Uncapped score', s.uncapped === null ? 'not scored' : s.uncapped);
    kv(f, 'Cap', s.cap ? s.cap + ' (' + s.capped_by.map(function (id) { return id + ' red'; }).concat(untested(s).map(function (id) { return id + ' not tested'; })).join(', ') + ')' : 'none');
    if (s.catalogue_reach) kv(f, 'Catalogue checks runnable', s.catalogue_reach.runnable + ' of ' + s.catalogue_reach.total);
    kv(f, 'Extracted', when(snap.extracted_at));
    kv(f, 'Packs', (snap.packs || []).map(function (p) { return p.title; }).join(', ') || 'none');
    kv(f, 'Scoring version', s.scoring_version + ' / catalogue ' + (snap.catalogue_version || '?'));
    $('disclaimer').textContent = s.disclaimer || 'This score is a diagnostic of the checks that ran. It is not an audit opinion.';
  }

  /* ---------- pillars ---------- */
  function counts(data, filter) {
    var n = { red: 0, amber: 0, green: 0, error: 0, skipped: 0, total: 0 };
    Object.keys(data.snapshot.results).forEach(function (id) { if (filter && !filter(id)) return; var st = data.snapshot.results[id].status; if (n[st] !== undefined) { n[st]++; n.total++; } });
    return n;
  }
  function mixBar(n) {
    var bar = el('div', 'mix'), parts = [];
    ORDER.forEach(function (st) { if (!n[st]) return; var i = el('i', 'm-' + st); i.style.width = (n[st] / n.total * 100) + '%'; bar.appendChild(i); parts.push(n[st] + ' ' + STATUS[st].label.toLowerCase()); });
    bar.setAttribute('role', 'img'); bar.setAttribute('aria-label', parts.join(', ') || 'no results');
    return bar;
  }
  function mixLegend(n) {
    var lg = el('div', 'legend');
    ORDER.forEach(function (st) { if (!n[st]) return; var sp = el('span'); add(sp, el('i', 'm-' + st)); sp.appendChild(document.createTextNode(n[st] + ' ' + STATUS[st].label.toLowerCase())); lg.appendChild(sp); });
    return lg;
  }
  function renderPillars(data) {
    var s = data.score, p = $('pillars'); p.replaceChildren();
    PILLARS.forEach(function (k) {
      var v = s.pillars[k], card = el('div', 'card pillar'), n = counts(data, function (id) { return chk(data, id).pillar === k; });
      add(card, el('div', 'eyebrow', PILLAR[k].label + ' · ' + PILLAR[k].weight + '% of the score'));
      var bi = v.score === null ? -1 : bandOf(v.score);
      add(card, el('div', 'num', v.score === null ? '--' : v.score), el('div', 'small', v.score === null ? (!v.checks ? 'No runnable checks yet' : v.scored ? 'Not scored: coverage of the run is under 60%' : 'Not scored: no check returned a result') : BANDS[bi][2]));
      var sc = el('div', 'scale');
      BANDS.forEach(function (b, i) { var seg = el('i', 'bg' + (i + 1)); seg.style.width = ((b[1] - b[0]) / 550 * 100) + '%'; if (i === bi) seg.style.opacity = '1'; sc.appendChild(seg); });
      if (v.score !== null) { var mk = el('u'); mk.style.left = ((v.score - 300) / 550 * 100) + '%'; sc.appendChild(mk); }
      sc.setAttribute('role', 'img'); sc.setAttribute('aria-label', v.score === null ? 'not scored' : 'Sub-score ' + v.score + ' on a scale of 300 to 850');
      add(card, sc, add(el('div', 'legend'), el('span', null, '300'), el('span', 'pts', '850')));
      if (n.total) add(card, mixBar(n), mixLegend(n));
      add(card, el('p', 'small muted', v.scored + ' of ' + v.checks + ' checks scored · coverage ' + pct(v.coverage)));
      p.appendChild(card);
    });
  }

  /* ---------- trend ---------- */
  function renderTrend(data) {
    var box = $('trend'), key = $('trendkey'), tt = $('trendtable'); box.replaceChildren(); key.replaceChildren(); tt.replaceChildren();
    var pts_ = (data.trend || []).filter(function (p) { return p && typeof p.coverage === 'number'; }), n = pts_.length;
    if (!n) { add(box, el('p', 'muted small', 'No snapshots yet.')); return; }
    var W = Math.max(280, Math.min(900, box.clientWidth || 520)), H = 230, wide = W >= 430, m = { l: 34, r: wide ? 78 : 14, t: 16, b: 28 };
    var pw = W - m.l - m.r, ph = H - m.t - m.b;
    var X = function (i) { return m.l + (n === 1 ? pw / 2 : 10 + i * (pw - 20) / (n - 1)); }, Y = function (v) { return m.t + ph * (1 - (v - 300) / 550); };
    var g = sv('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, role: 'img', 'aria-label': 'Score trend over ' + plural(n, 'snapshot') + '. Latest: ' + (pts_[n - 1].score === null ? 'not scored' : pts_[n - 1].score + ', ' + pts_[n - 1].band) + '. The table below lists every point.' });
    BANDS.forEach(function (b, i) {
      g.appendChild(sv('rect', { 'class': 't-band f' + (i + 1), x: m.l, y: Y(b[1]).toFixed(1), width: pw, height: (Y(b[0]) - Y(b[1])).toFixed(1) }));
      if (wide) g.appendChild(sv('text', { x: m.l + pw + 8, y: ((Y(b[0]) + Y(b[1])) / 2 + 3.5).toFixed(1) }, b[2]));
    });
    [300, 580, 670, 740, 800, 850].forEach(function (v) {
      g.appendChild(sv('line', { 'class': 't-grid', x1: m.l, x2: m.l + pw, y1: Y(v).toFixed(1), y2: Y(v).toFixed(1) }));
      if (v !== 850) g.appendChild(sv('text', { x: m.l - 6, y: (Y(v) + 3.5).toFixed(1), 'text-anchor': 'end' }, v));
    });
    g.appendChild(sv('text', { x: m.l - 6, y: (Y(850) + 3.5).toFixed(1), 'text-anchor': 'end' }, 850));
    var d = '', pen = false;
    pts_.forEach(function (p, i) { if (p.score === null) { pen = false; return; } d += (pen ? ' L ' : ' M ') + X(i).toFixed(1) + ' ' + Y(p.score).toFixed(1); pen = true; });
    if (d) g.appendChild(sv('path', { 'class': 't-line', d: d.trim() }));
    var cross = sv('line', { 'class': 't-cross', y1: m.t, y2: m.t + ph, x1: 0, x2: 0, visibility: 'hidden' }); g.appendChild(cross);
    var every = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(pw / 58))));
    pts_.forEach(function (p, i) {
      var x = X(i), y = Y(p.score === null ? 300 : p.score), mark;
      if (p.score === null) mark = sv('circle', { 'class': 't-null', cx: x.toFixed(1), cy: y.toFixed(1), r: 4.5 });
      else if (p.restated) mark = sv('rect', { 'class': 't-rest', x: (x - 4.5).toFixed(1), y: (y - 4.5).toFixed(1), width: 9, height: 9, transform: 'rotate(45 ' + x.toFixed(1) + ' ' + y.toFixed(1) + ')' });
      else mark = sv('circle', { 'class': 't-dot', cx: x.toFixed(1), cy: y.toFixed(1), r: 4.5 });
      g.appendChild(mark);
      if (i % every === 0 || i === n - 1) if (i === n - 1 || (n - 1 - i) >= every * 0.6) g.appendChild(sv('text', { x: x.toFixed(1), y: H - 8, 'text-anchor': n === 1 ? 'middle' : i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle' }, String(p.extracted_at || '').slice(5, 10) || '#' + (i + 1)));
    });
    var lastP = pts_[n - 1];
    if (lastP.score !== null) g.appendChild(sv('text', { 'class': 't-last', x: X(n - 1).toFixed(1), y: (Y(lastP.score) - 10).toFixed(1), 'text-anchor': n === 1 ? 'middle' : 'end' }, lastP.score));
    var tip = el('div', 'tip'); tip.hidden = true;
    function show(i) {
      var p = pts_[i]; cross.setAttribute('x1', X(i).toFixed(1)); cross.setAttribute('x2', X(i).toFixed(1)); cross.setAttribute('visibility', 'visible');
      tip.replaceChildren();
      add(tip, el('b', null, p.score === null ? 'Not scored' : p.score + ' · ' + p.band), el('div', null, when(p.extracted_at)),
        el('div', null, p.score === null ? 'Coverage ' + pct(p.coverage) + ', under the 60% a score needs' : 'Uncapped ' + p.uncapped + (p.cap ? ', cap ' + p.cap : '') + ' · coverage ' + pct(p.coverage)),
        p.restated ? el('div', null, 'Restated: taken under an earlier catalogue, scoring version or parameter set.') : null);
      tip.hidden = false;
      var left = X(i) + 12; if (left > W - 240) left = Math.max(0, X(i) - 12 - 240);
      tip.style.left = left + 'px'; tip.style.top = (H - 4) + 'px'; // under the plot, so it never hides a point
    }
    function hide() { tip.hidden = true; cross.setAttribute('visibility', 'hidden'); }
    var hit = sv('rect', { x: 0, y: 0, width: W, height: H, fill: 'transparent' });
    function near(e) {
      var r = g.getBoundingClientRect(), x = (e.clientX - r.left) * (W / (r.width || W)), best = 0, bd = 1e9;
      for (var i = 0; i < n; i++) { var dd = Math.abs(X(i) - x); if (dd < bd) { bd = dd; best = i; } }
      show(best);
    }
    hit.addEventListener('mousemove', near); hit.addEventListener('click', near); hit.addEventListener('mouseleave', hide);
    g.appendChild(hit); add(box, g, tip);

    var k1 = el('span'); add(k1, el('i', 'key')); k1.appendChild(document.createTextNode('Scored run')); key.appendChild(k1);
    if (pts_.some(function (p) { return p.restated; })) { var k2 = el('span'); add(k2, el('i', 'key rest')); k2.appendChild(document.createTextNode('Restated under today\'s catalogue')); key.appendChild(k2); }
    if (pts_.some(function (p) { return p.score === null; })) { var k3 = el('span'); add(k3, el('i', 'key null')); k3.appendChild(document.createTextNode('Not scored (coverage under 60%), marked on the baseline')); key.appendChild(k3); }
    if (n === 1) add(key, el('span', null, 'One snapshot so far. Run again later to see the line.'));

    var det = el('details'), tb = el('table'), th = el('thead'), hr = el('tr'), body = el('tbody');
    add(det, el('summary', null, 'Show the trend as a table'));
    ['Extracted', 'Score', 'Band', 'Uncapped', 'Cap', 'Coverage', 'Note'].forEach(function (h, i) { hr.appendChild(el('th', i > 0 && i !== 2 && i !== 6 ? 'num' : null, h)); });
    pts_.forEach(function (p) {
      var tr = el('tr');
      add(tr, el('td', null, when(p.extracted_at)), el('td', 'num', p.score === null ? '--' : p.score), el('td', null, p.band), el('td', 'num', p.uncapped === null ? '--' : p.uncapped), el('td', 'num', p.cap || 'none'), el('td', 'num', pct(p.coverage)), el('td', null, p.restated ? 'Restated' : ''));
      body.appendChild(tr);
    });
    add(th, hr); add(tb, th, body); add(det, add(el('div', 'tablewrap'), tb)); tt.appendChild(det);
  }

  /* ---------- what moved ---------- */
  function renderMoved(data) {
    var m = $('moved'), lede = $('movedlede'); m.replaceChildren();
    if (!data.moved) { lede.textContent = 'Nothing to compare yet.'; add(m, add(el('div', 'callout info'), el('p', 'small', 'This is the first snapshot in this browser. Run again later (the history stays here) to see which checks moved the score, and by how many points.'))); return; }
    var mv = data.moved;
    if (mv.refused) {
      lede.textContent = 'Not compared with the last run.';
      add(m, add(el('div', 'callout'), el('p', 'small', mv.notes[0] || 'The previous run used a different parameter set.')));
      return;
    }
    lede.textContent = mv.delta === null ? 'Score change not available: one of the two runs was not scored.'
      : 'Score ' + mv.from + ' to ' + mv.to + ' (' + signed(mv.delta) + '; uncapped ' + signed(mv.uncapped_delta) + '). Bars show the points each check added or took away.';
    mv.notes.forEach(function (t) { add(m, add(el('div', 'callout'), el('p', 'small', t.charAt(0).toUpperCase() + t.slice(1) + '.'))); });
    if (!mv.moves.length) { add(m, el('p', 'muted small', 'No check changed status or points.')); return; }
    var max = mv.moves.reduce(function (a, x) { return Math.max(a, Math.abs(x.points)); }, 0) || 1;
    mv.moves.forEach(function (x) {
      var row = el('div', 'mv'), nm = el('div', 'mv-name'), st = el('div', 'mv-st'), dv = el('div', 'dv'), bar = el('i', x.points >= 0 ? 'up' : 'down');
      add(st, pill(x.from), el('span', 'muted', '→'), pill(x.to), el('span', 'code muted', x.check));
      add(nm, el('div', 't small', title(data, x.check)), st);
      bar.style.width = (Math.abs(x.points) / max * 50) + '%'; if (x.points) dv.appendChild(bar);
      dv.setAttribute('role', 'img'); dv.setAttribute('aria-label', signed(x.points) + ' points');
      add(row, nm, dv, el('div', 'mv-val', signed(x.points)));
      m.appendChild(row);
    });
    add(m, add(el('div', 'legend'), add(el('span'), el('i', 'key')), el('span', null, 'Right of the line: points gained. Left: points lost.')));
  }

  /* ---------- drill-down ---------- */
  function fmtMetric(r, rule) {
    if (r.metric === null || r.metric === undefined) return '';
    if (rule && rule.metric === 'rate') return (Math.round(r.metric * 1000) / 10) + '%';
    return String(r.metric);
  }
  function fmtThreshold(v, rule) { return v === null || v === undefined ? '?' : rule.metric === 'rate' ? (Math.round(v * 1000) / 10) + '%' : String(v); }
  function resultBlock(data, id) {
    var r = data.snapshot.results[id], c = chk(data, id), rule = c.rule, d = el('div', 'wide'), s = data.score;
    add(d, el('span', 'lab', 'Result'));
    var line = el('div', 'mv-st'); add(line, pill(r.status), el('span', 'small', (STATUS[r.status] || {}).means || '')); add(d, line);
    if (r.detail) add(d, el('p', 'small', 'Reason: ' + (REASON[r.detail] || r.detail) + ' (' + r.detail + ').'));
    if (r.metric !== null && r.metric !== undefined) {
      var what = rule && rule.metric === 'rate' ? fmtMetric(r, rule) + ' of the population fails' : plural(r.failing === null || r.failing === undefined ? r.metric : r.failing, 'failing record');
      add(d, el('p', 'small', 'Measured: ' + what + (r.population != null && r.failing != null ? ' (' + r.failing + ' of ' + r.population + ').' : '.')));
      if (rule && typeof rule.green_max === 'number' && typeof rule.amber_max === 'number') {
        var hi = Math.max(r.metric, rule.amber_max, rule.green_max) * 1.25 || (rule.metric === 'rate' ? 0.05 : 4), bar = el('div', 'tbar');
        var zg = el('i', 'm-green'), za = el('i', 'm-amber'), zr = el('i', 'm-red'), mk = el('u');
        zg.style.width = (rule.green_max / hi * 100) + '%'; za.style.width = ((rule.amber_max - rule.green_max) / hi * 100) + '%'; zr.style.flex = '1';
        mk.style.left = Math.min(100, r.metric / hi * 100) + '%';
        add(bar, zg, rule.amber_max > rule.green_max ? za : null, zr, mk);
        bar.setAttribute('role', 'img'); bar.setAttribute('aria-label', 'Measured ' + fmtMetric(r, rule) + ' against thresholds: green up to ' + fmtThreshold(rule.green_max, rule) + ', amber up to ' + fmtThreshold(rule.amber_max, rule));
        add(d, bar);
        var lg = el('div', 'legend');
        [['m-green', 'Green: up to ' + fmtThreshold(rule.green_max, rule)], rule.amber_max > rule.green_max ? ['m-amber', 'Amber: up to ' + fmtThreshold(rule.amber_max, rule)] : null, ['m-red', 'Red: above ' + fmtThreshold(rule.amber_max, rule)]].forEach(function (x) { if (!x) return; var sp = el('span'); add(sp, el('i', x[0])); sp.appendChild(document.createTextNode(x[1])); lg.appendChild(sp); });
        add(lg, el('span', null, 'Marker: this run, ' + fmtMetric(r, rule)));
        add(d, lg);
      }
    }
    var cts = s.contributions[id], facts = [];
    if (cts !== undefined) facts.push(cts < 0 ? 'Costs ' + pts(cts) + ' points on the uncapped score' : 'Loses no points');
    else facts.push('Not scored in this run');
    if (s.capped_by.indexOf(id) >= 0) facts.push('one of the severity-5 reds behind the cap');
    if (untested(s).indexOf(id) >= 0) facts.push('a severity-5 check that was not tested, so it caps the score at 669');
    if (r.evidence && r.evidence.length) facts.push(plural(r.evidence.length, 'evidence id') + ' kept, hashed');
    add(d, el('p', 'small muted', facts.join(' · ') + '.'));
    return d;
  }
  function rowBody(data, id) {
    var c = chk(data, id), r = data.snapshot.results[id], w = whyOf(c), b = el('div', 'rowbody');
    var lead = el('div', 'lead'); add(lead, el('span', 'lab', w.generic ? 'Why it matters (general guidance)' : 'Why it matters'), el('p', w.generic ? 'generic' : null, w.text)); add(b, lead);
    var g = el('div', 'dgrid');
    add(g, resultBlock(data, id));
    add(g, txt(c.why_it_matters) ? block('Business risk', txt(c.business_risk)) : null, block('Who is affected', txt(c.affected)), block('Next step', nextOf(c)), txt(c.next_step) ? block('How to fix', txt(c.fix_hint)) : null);
    var tags = el('div', 'tags');
    list(c.impact_area).forEach(function (t) { add(tags, el('span', 'tag', 'Impact: ' + t)); });
    if (c.domain) add(tags, el('span', 'tag', 'Domain: ' + String(c.domain).replace(/_/g, ' ')));
    if (r.pack) add(tags, el('span', 'tag', 'Pack: ' + r.pack));
    add(g, block('Source', txt(c.source), 'wide'), add(el('div', 'wide'), tags));
    add(b, g); return b;
  }
  function renderRow(data, id) {
    var s = data.score, r = data.snapshot.results[id], c = chk(data, id), row = el('div', 'row'), head = el('button', 'rowhead'), nm = el('div', 'nm');
    var lost = s.contributions[id], body = null;
    add(nm, el('div', 't', r.title || c.title || id), el('div', 'code muted', id + (r.detail ? ' · ' + r.detail : '')));
    var metric = fmtMetric(r, c.rule);
    add(head, pill(r.status), nm,
      el('span', 'm x muted', metric ? metric + (r.population != null && r.failing != null ? ' (' + r.failing + ' of ' + r.population + ')' : '') : ''),
      el('span', 'm p' + (lost < 0 ? ' pts loss' : ' muted'), lost === undefined ? 'not scored' : lost < 0 ? '−' + pts(lost) + ' pts' : 'no points lost'),
      el('span', 'chev', '›'));
    head.setAttribute('type', 'button');
    function set(open) {
      view.open[id] = open; head.setAttribute('aria-expanded', open ? 'true' : 'false'); row.className = 'row' + (open ? ' open' : '');
      if (open && !body) { body = rowBody(data, id); row.appendChild(body); }
      if (body) body.hidden = !open;
    }
    head.addEventListener('click', function () { set(!view.open[id]); });
    row.appendChild(head); set(!!view.open[id]);
    return row;
  }
  function renderChecks(data) {
    var s = data.score, snap = data.snapshot, all = Object.keys(snap.results), n = counts(data);
    var chips = $('fstatus'); chips.replaceChildren();
    ORDER.forEach(function (st) {
      if (!n[st]) return;
      var b = el('button', 'chip'); b.setAttribute('type', 'button'); b.setAttribute('aria-pressed', view.status[st] ? 'true' : 'false');
      add(b, el('span', null, STATUS[st].glyph + ' ' + STATUS[st].label), el('span', 'c', n[st]));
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
    if (!ids.length) { add(box, el('p', 'muted small', 'No checks match these filters.')); return; }
    function mixText(list_) { var c = { red: 0, amber: 0, green: 0, error: 0, skipped: 0 }; list_.forEach(function (id) { c[snap.results[id].status]++; }); return ORDER.filter(function (st) { return c[st]; }).map(function (st) { return c[st] + ' ' + STATUS[st].label.toLowerCase(); }).join(', '); }
    if (view.group === 'pillar') {
      PILLARS.concat(['']).forEach(function (pk) {
        var mine = ids.filter(function (id) { return (PILLAR[chk(data, id).pillar] ? chk(data, id).pillar : '') === pk; });
        if (!mine.length) return;
        var grp = el('div', 'grp'), gh = el('div', 'grp-h'), ps = s.pillars[pk];
        add(gh, el('h3', null, pk ? PILLAR[pk].label : 'Other'), el('span', 'small muted', (ps && ps.score !== null ? 'Sub-score ' + ps.score + ' · ' : '') + mixText(mine)));
        add(grp, gh);
        [5, 4, 3, 2, 1, 0].forEach(function (sev) {
          var rows = mine.filter(function (id) { return (chk(data, id).severity || 0) === sev; });
          if (!rows.length) return;
          var sh = el('div', 'sub-h'); add(sh, sev ? sevChip(sev) : el('span', 'sev', 'Severity not set'), el('span', 'tiny muted', plural(rows.length, 'check'))); add(grp, sh);
          rows.forEach(function (id) { grp.appendChild(renderRow(data, id)); });
        });
        box.appendChild(grp);
      });
    } else if (view.group === 'status') {
      ORDER.forEach(function (st) {
        var mine = ids.filter(function (id) { return snap.results[id].status === st; });
        if (!mine.length) return;
        var grp = el('div', 'grp'), gh = el('div', 'grp-h');
        add(gh, add(el('h3'), pill(st)), el('span', 'small muted', plural(mine.length, 'check') + ' · ' + STATUS[st].means)); add(grp, gh);
        mine.forEach(function (id) { grp.appendChild(renderRow(data, id)); });
        box.appendChild(grp);
      });
    } else ids.forEach(function (id) { box.appendChild(renderRow(data, id)); });
  }

  function render(data) {
    $('intro').hidden = true; $('results').hidden = false;
    // open the checks that lose points by default the first time, so the "why" is one glance away
    view.open = {}; view.all = false; $('expand').textContent = 'Expand all';
    if (data.score.reason_codes.length) view.open[data.score.reason_codes[0]] = true;
    renderGauge(data.score); renderFacts(data); renderInsights(data); renderPillars(data); renderNotTested(data); renderFrameworks(data); renderTrend(data); renderMoved(data); renderChecks(data);
  }

  /* ---------- run (chunked: plan, batches until none remain, then a light scoring call; health/server.mjs) ---------- */
  function fail(msg) { var e = new Error(msg); e.shown = true; return e; }
  function post(path, body) {
    return fetch(path, { method: 'POST', credentials: 'same-origin', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) {
        if (r.ok) return r.json();
        throw fail(r.status === 401 ? 'Your Workday sign-in has expired. Reload the page to sign in again.'
          : r.status === 429 ? 'Too many runs in the last few minutes. Wait a little and try again.'
          : r.status === 409 ? 'The run took too long and expired. Press Run checks to start again.'
          : 'The run failed (HTTP ' + r.status + ').');
      }, function () { throw fail('The run failed: no answer from the server.'); });
  }
  function run() {
    $('run').disabled = true; setStatus('Starting a run against your tenant.');
    var hist = loadHist(), plan = null, results = {}, calls = 0, answered = 0, unauthorized = 0, packOf = {};
    $('runcard').hidden = false; $('runtitle').textContent = 'Starting'; $('runsub').textContent = 'Asking the server for the list of checks.';
    $('pfill').style.width = '0%'; $('steps').replaceChildren(); $('tally').replaceChildren();
    function progress(nowPack) {
      var done = Object.keys(results).length, total = plan.checks.length || 1, bar = $('pbar');
      $('pfill').style.width = Math.round(done / total * 100) + '%';
      bar.setAttribute('aria-valuemax', total); bar.setAttribute('aria-valuenow', done);
      $('runtitle').textContent = done >= plan.checks.length ? 'Scoring' : 'Running checks';
      $('runsub').textContent = done + ' of ' + plan.checks.length + ' checks done · ' + plural(calls, 'read call') + ' to Workday so far';
      var st = $('steps'); st.replaceChildren();
      plan.packs.forEach(function (pk, i) {
        var mine = pk.checks.filter(function (id) { return packOf[id] === pk.title; }), got = mine.filter(function (id) { return results[id]; }).length;
        var state = got >= mine.length ? 'done' : pk.title === nowPack ? 'now' : '', li = el('li', state);
        add(li, el('span', 'dot', state === 'done' ? '✓' : i + 1), el('span', null, pk.title), el('span', 'muted', got + '/' + mine.length + (state === 'done' ? ' done' : state === 'now' ? ' running' : ' waiting')));
        st.appendChild(li);
      });
      var n = { red: 0, amber: 0, green: 0, error: 0, skipped: 0 }, tl = $('tally'); tl.replaceChildren();
      Object.keys(results).forEach(function (id) { if (n[results[id].status] !== undefined) n[results[id].status]++; });
      ORDER.forEach(function (s) { if (n[s]) { var p = pill(s); p.appendChild(document.createTextNode(' ' + n[s])); tl.appendChild(p); } });
    }
    function step(ids) {
      if (!ids.length) return null;
      progress(packOf[ids[0]]);
      setStatus('Running checks: ' + Object.keys(results).length + ' of ' + plan.checks.length + ' done, now ' + (packOf[ids[0]] || 'checks') + '.');
      return post('/health/run', { run: plan.run, checks: ids }).then(function (b) {
        Object.keys(b.results).forEach(function (id) { results[id] = b.results[id]; });
        calls += b.calls; answered += b.answered; unauthorized += b.unauthorized_calls;
        if (!Array.isArray(b.remaining) || b.remaining.length >= ids.length) throw fail('The run failed: a batch made no progress.');
        return step(b.remaining);
      });
    }
    post('/health/run', {})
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
          fetch('/health/signout', { method: 'POST', credentials: 'same-origin' }).catch(function () {});
          throw fail('Your Workday sign-in has expired. Reload the page to sign in again.');
        }
        setStatus('Scoring ' + Object.keys(results).length + ' checks.');
        var ordered = {};
        plan.checks.forEach(function (id) { if (results[id]) ordered[id] = results[id]; });
        return post('/health/score', { run: plan.run, results: statusOnly({ results: ordered }, true).results, history: hist.map(function (h) { return statusOnly(h); }) })
          .then(function (sc) {
            var snap = {};
            Object.keys(sc.meta).forEach(function (k) { snap[k] = sc.meta[k]; });
            snap.results = ordered; // same snapshot shape as a one-request run: meta fields, then results
            var data = { snapshot: snap, score: sc.score, moved: sc.moved, trend: sc.trend || [], checks: sc.checks || {}, calls: calls };
            last = data; hist.push(snap); saveHist(hist);
            render(data); $('dl').disabled = false;
            setStatus('Done: ' + Object.keys(snap.results).length + ' checks, ' + calls + ' read calls. ' + loadHist().length + ' snapshot(s) kept in this browser.');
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
  $('clear').addEventListener('click', function () { try { localStorage.removeItem(KEY); } catch (e) {} setStatus('History cleared in this browser.'); introHist(); });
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
  // theme: auto follows the system; the choice is remembered in this browser
  var themes = ['auto', 'light', 'dark'], theme = 'auto';
  try { var t0 = localStorage.getItem(THEME); if (themes.indexOf(t0) >= 0) theme = t0; } catch (e) {}
  function applyTheme() { var r = document.documentElement; if (r) { if (theme === 'auto') r.removeAttribute('data-theme'); else r.setAttribute('data-theme', theme); } $('theme').textContent = 'Theme: ' + theme; }
  $('theme').addEventListener('click', function () { theme = themes[(themes.indexOf(theme) + 1) % 3]; try { localStorage.setItem(THEME, theme); } catch (e) {} applyTheme(); });
  applyTheme();
  var rt = null;
  if (typeof window !== 'undefined' && window.addEventListener) window.addEventListener('resize', function () { clearTimeout(rt); rt = setTimeout(function () { if (last) renderTrend(last); }, 150); });
  introHist();
  setStatus('Press Run checks to read your tenant now.');
})();
`;

const MARK = '__NONCE__';
const PAGE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Tenant health</title>
<style nonce="${MARK}">${CSS}</style></head>${BODY}
<script nonce="${MARK}">${SCRIPT}</script></body></html>`.split(MARK);

export function pageHtml(nonce) {
  return PAGE.join(nonce);
}
