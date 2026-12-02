// Inlines the shared design system (AI-030) into the Project status page (MAP-027).
// The page is published as an Artifact, which may only load fonts from outside, so design.css, ui.js and the chart
// builders are copied in between "ds:begin" and "ds:end" markers. Run after `node design/build.mjs`:
//   node backlog/status/sync_design.mjs          rewrite the blocks
//   node backlog/status/sync_design.mjs --check  exit 1 when a block differs from design/dist (CI)
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DIST = path.join(HERE, '..', '..', 'design', 'dist');
const PAGE = path.join(HERE, 'index.html');
const BLOCKS = [
  ['design.css', '/* ds:begin design.css (generated, do not edit) */', '/* ds:end design.css */'],
  ['ui.js', '/* ds:begin ui.js (generated, do not edit) */', '/* ds:end ui.js */'],
  ['charts.mjs', '/* ds:begin charts.mjs (generated, do not edit) */', '/* ds:end charts.mjs */'],
];

export function sync(html) {
  for (const [file, open, close] of BLOCKS) {
    const a = html.indexOf(open), b = a < 0 ? -1 : html.indexOf(close, a);
    if (a < 0 || b < a) throw new Error(`index.html has no ${file} block`);
    const body = readFileSync(path.join(DIST, file), 'utf8').replace(/<\/(script|style)/gi, '<\\/$1');
    if (file !== 'design.css' && /<!--|<script/i.test(body)) throw new Error(`${file} holds <!-- or <script, which would break the inline script`);
    html = html.slice(0, a + open.length) + '\n' + body.trimEnd() + '\n' + html.slice(b);
  }
  return html;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const now = readFileSync(PAGE, 'utf8'), want = sync(now);
  if (process.argv.includes('--check')) {
    if (now !== want) { console.error('backlog/status/index.html is stale: run node backlog/status/sync_design.mjs'); process.exit(1); }
    console.log('status page design blocks match design/dist');
  } else { writeFileSync(PAGE, want); console.log('status page design blocks rewritten'); }
}
