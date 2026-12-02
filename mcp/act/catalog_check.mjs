// AI-010: every table and column of the target schema (core, HR, Finance, PSA, as the act reference database builds
// it) has a comment and a sensitivity class, so the describe tool can explain it and knows who may see it.
//
//   node mcp/act/catalog_check.mjs            # exit 1 naming each object that has no comment or no class
//   node mcp/act/catalog_check.mjs --base <git ref>   # also fail when the baseline has a line the ref's copy lacks
//   node mcp/act/catalog_check.mjs --write-baseline
//
// The module schemas (blueprint/hr, finance, psa schema.sql) predate the rule: the objects they had without a
// comment on 2026-12-02 are listed in catalog_baseline.txt. That list can only shrink. A new table or column with no
// comment fails, and so does a baseline line whose object now has a comment (remove the line).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
import { openReferenceDb, SCHEMAS } from './db.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const BASELINE = path.join(HERE, 'catalog_baseline.txt');

// The act contract's own stores (mcp/act/schema.sql) and the fixtures are not the target schema.
const ACT_ONLY = /^public\.(act_|fixture_)/;

export async function catalogGaps(db) {
  const { rows } = await db.query(`
    select n.nspname || '.' || c.relname || coalesce('.' || a.attname, '') as obj,
           case when a.attname is null then obj_description(c.oid, 'pg_class') is null
                else col_description(c.oid, a.attnum) is null end as no_comment,
           a.attname is not null and not exists (select 1 from catalog_column_class k where k.table_schema = n.nspname
                and k.table_name = c.relname and k.column_name = a.attname) as no_class
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
     where n.nspname = any($1) and c.relkind in ('r', 'p') and not c.relispartition
    union all
    select n.nspname || '.' || c.relname, obj_description(c.oid, 'pg_class') is null, false
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where n.nspname = any($1) and c.relkind in ('r', 'p') and not c.relispartition`, [SCHEMAS]);
  const noComment = new Set(), noClass = new Set();
  for (const r of rows) {
    if (ACT_ONLY.test(r.obj)) continue;
    if (r.no_comment) noComment.add(r.obj);
    if (r.no_class) noClass.add(r.obj);
  }
  return { noComment: [...noComment].sort(), noClass: [...noClass].sort() };
}

export const readBaseline = (file = BASELINE) =>
  fs.existsSync(file) ? fs.readFileSync(file, 'utf8').split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#')) : [];

export function judge({ noComment, noClass }, baseline) {
  const base = new Set(baseline), missing = new Set(noComment), errors = [];
  for (const o of noComment) if (!base.has(o) || isCore(o)) errors.push(`${o}: no comment; add COMMENT ON in its schema file`);
  for (const o of noClass) errors.push(`${o}: no sensitivity class; add a row to security/sensitivity/register.csv`);
  for (const o of base) if (!missing.has(o)) errors.push(`${o}: has a comment now; remove it from mcp/act/catalog_baseline.txt`);
  return errors;
}

/** Lines the baseline gained against the copy at a git ref (the base branch in CI): the list may only shrink. */
export function baselineGrowth(current, baseText) {
  if (baseText == null) return [];
  const base = new Set(baseText.split('\n').map((l) => l.trim()).filter((l) => l && !l.startsWith('#')));
  return current.filter((o) => !base.has(o)).map((o) => `${o}: added to mcp/act/catalog_baseline.txt; the baseline only shrinks, add the comment instead`);
}

function baselineAt(ref) {
  try {
    return execFileSync('git', ['show', `${ref}:mcp/act/catalog_baseline.txt`], { cwd: path.join(HERE, '..', '..'), encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
  } catch { return null; }   // the ref has no baseline yet (the PR that adds it)
}

// Core objects are never baselined: the core has a comment on everything (migration 0037).
let coreTables;
function isCore(obj) {
  coreTables ??= new Set(fs.readFileSync(path.join(HERE, '..', '..', 'security', 'sensitivity', 'register.csv'), 'utf8')
    .split('\n').filter((l) => l.startsWith('core,')).map((l) => l.split(',')[1]));
  const [schema, table] = obj.split('.');
  return schema === 'public' && coreTables.has(table);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const db = await openReferenceDb();
  try {
    const gaps = await catalogGaps(db);
    if (process.argv.includes('--write-baseline')) {
      const lines = gaps.noComment.filter((o) => !isCore(o));
      fs.writeFileSync(BASELINE, ['# AI-010: module objects that had no comment on 2026-12-02. This list only shrinks.',
        '# Add the comment in the module schema file and remove the line. Never add a line.', ...lines, ''].join('\n'));
      console.log(`wrote ${lines.length} lines to mcp/act/catalog_baseline.txt`);
    } else {
      const errors = judge(gaps, readBaseline());
      const i = process.argv.indexOf('--base');
      if (i > 0) errors.push(...baselineGrowth(readBaseline(), baselineAt(process.argv[i + 1])));
      for (const e of errors) console.log(`ERROR ${e}`);
      const base = readBaseline().length;
      console.log(errors.length ? `catalog check: ${errors.length} problems` : `catalog check OK: every table and column has a comment and a class (${base} module objects still on the baseline)`);
      process.exitCode = errors.length ? 1 : 0;
    }
  } finally { await db.close(); }
}
