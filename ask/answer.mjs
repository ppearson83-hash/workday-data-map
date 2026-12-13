// AI-009: answer a plain-language people question with the query, the metric definitions and the data date shown.
//
//   answer(db, { person_id, question, model })   a model (text_to_sql class, ai/routing.json) writes the SQL
//   answer(db, { person_id, question, sql })     the SQL is given (a saved question, or written by the person)
//   saveQuestion(result) / rerun(db, person_id, saved)   a saved question reruns its stored SQL with no model call
//
// The SQL runs as the asking person, never as an owner: one transaction with their sign-in claims and the
// core_app role, so row-level security on employment, assignment, compensation, leave and tasks decides what they
// see (the rpt_* views are security_invoker, HR-007). The guard below keeps the query to the governed people
// analytics views, so every figure comes with the view's column comments and the rpt_metric definitions behind it.
//
// Every answer carries:
//   sql          the statement that ran
//   views        each rpt view read, with its comment and its column comments
//   metrics      the rpt_metric rows (definition and formula) whose source is one of those views
//   data_date    the newest date among the rows read in the dated views (as_of, effective_date, month, open_since);
//                views with no date column are read live, so their date is today
//   visible      for each view, how many rows this person can see: every figure covers only those rows
//   status       answered | cannot_see (pay asked for, none visible) | out_of_scope (the guard or the model said no)
//
// Small groups (SEC-050, decision 2026-12-03): an aggregate over rows the reader can already see is not suppressed.
// People figures beyond the reader's own rows go through rpt_aggregate, which suppresses cells under 5; the hand-off
// is added when SEC-050's function exists (see ask/README.md).
import { extractSql } from '../nl2sql/guard.mjs';
import { route } from '../ai/router.mjs';
import { sessionClaims } from '../mcp/act/claims.mjs';

/** The views a question may read, with the column that dates each row (null: read live, today's figures). */
export const VIEWS = {
  rpt_headcount: 'as_of', rpt_movements: 'effective_date', rpt_absence: 'month', rpt_open_tasks: 'open_since',
  rpt_comp_bands: null, rpt_open_positions: null, rpt_process_cycle_time: null, rpt_span_of_control: null,
};
/** Other objects a question may use: the metric definitions, and the organisation and job profile tables an id in the
 * views points at, for names and codes (the AI-008 schema card; neither holds a walled column, SEC-010). Read live. */
export const REFERENCE = ['rpt_metric', 'org_unit', 'job_profile'];
/** Columns of the reference tables that are not described to the model (as on the AI-008 card). */
export const HIDDEN_COLUMNS = { org_unit: ['attributes', 'created_at'], job_profile: ['attrs'] };
export const RPT_FUNCTIONS = { rpt_headcount_on: 'as_of', rpt_movements_between: 'effective_date', rpt_annualise: null, rpt_aggregate: null };
/** SEC-050: people figures over everyone the reader may total, small groups suppressed, every call logged. */
export const AGGREGATE = 'rpt_aggregate';
/** What an agent session may read (SEC-050): no view with a row per person, so people figures come from rpt_aggregate. */
export const AGENT_READS = ['rpt_open_positions', 'rpt_process_cycle_time', 'rpt_metric', 'org_unit', 'job_profile', AGGREGATE];
/** The view whose columns an as-of function returns: its comments describe the function's answer. */
export const FUNCTION_VIEWS = { rpt_headcount_on: 'rpt_headcount', rpt_movements_between: 'rpt_movements', rpt_aggregate: 'rpt_metric' };
/** Pay columns: asked for and none visible means "I cannot see that". */
export const PAY_COLUMNS = ['annual_base_pay', 'compa_ratio', 'range_position'];
export const MAX_ROWS = 500;
export const MAX_SQL = 4000;
export const MAX_READS = 4;
/** View columns that share a name with a catalog function, and are safe as x.col: name(x) is only a cast to the name
 * type. A test fails if any other allowed column is named like a function. */
export const DOT_SAFE = new Set(['name']);

// Functions a query may call: aggregates, arithmetic, dates and text. Anything else, including every core function,
// set_config and current_setting (either could change who the query runs as), is refused.
const SAFE_FUNCTIONS = new Set(`count sum avg min max round trunc floor ceil ceiling abs coalesce nullif greatest least
  date_trunc date_part extract age make_date to_char now percentile_cont percentile_disc mode stddev stddev_pop
  stddev_samp variance var_pop var_samp string_agg array_agg bool_and bool_or every rank dense_rank row_number ntile
  percent_rank cume_dist lag lead first_value last_value upper lower initcap length trim btrim ltrim rtrim substring
  left right concat replace position split_part cast`.split(/\s+/).filter(Boolean));
// Keywords that can stand before an opening bracket without being a function call.
const KEYWORDS = new Set(`select from where and or not in exists any all some as on using join lateral filter over
  within group by order partition having values case when then else end is null between like ilike interval with
  distinct union intersect except limit offset rows range preceding following current row unbounded asc desc nulls
  first last true false`.split(/\s+/).filter(Boolean));
const DENY = /\b(insert|update|delete|merge|create|alter|drop|truncate|grant|revoke|copy|call|do|execute|prepare|listen|notify|lock|set|reset|begin|commit|rollback|savepoint|vacuum|analyze|refresh|security|import|load|into|share|nowait|skip)\b/i;

// Blank out comments and string literals in ONE left-to-right pass, as Postgres reads them: a comment marker inside a
// string is part of the string, and a quote inside a comment is part of the comment. Two passes (comments, then
// strings) let '--' hide the rest of a line from the checks while Postgres runs it. A -- comment ends at \n or \r,
// as in Postgres. Block comments are refused outright (guardQuestionSql), because Postgres nests them and a lexer
// that does not would end one early. Backslashes, E'' and U&'' strings, $ (dollar quoting) and quoted identifiers
// are refused before this runs, so plain '...' with '' is the only string form left.
const LEX = /--[^\n\r]*|\/\*[\s\S]*?(?:\*\/|$)|'(?:[^']|'')*'?/g;
const code = (sql) => sql.replace(LEX, (m) => (m[0] === "'" ? "''" : ' '));
const lexProblems = (sql) => {
  for (const m of sql.matchAll(LEX)) {
    if (m[0].startsWith('/*')) return 'uses a /* */ comment, which is not allowed';
    if (m[0][0] === "'" && (m[0].length < 2 || !m[0].endsWith("'") || /^'(?:[^']|'')*$/.test(m[0]))) return 'leaves a string open';
  }
  return null;
};

/**
 * Guard model or person SQL. `relations` is every table and view name in the database, so a name that is one of
 * them but not an allowed view is refused wherever it appears. `routines` is every function name, catalog ones
 * included: a dotted name like h.fn or (expr).fn is fn(h) in Postgres, so a second part that names one is refused. `columns` is every column
 * name of the allowed views and tables: such a name is not taken for a read of the table it shares a name with. Returns { ok, sql, views, functions } or
 * { ok: false, reason }.
 */
export function guardQuestionSql(raw, relations = [], routines = [], schemas = [], columns = []) {
  const sql = String(raw ?? '').trim().replace(/;\s*$/, '').trim();
  if (!sql) return { ok: false, reason: 'no query' };
  if (sql.length > MAX_SQL) return { ok: false, reason: 'the query is too long' };
  const lexed = lexProblems(sql);
  if (lexed) return { ok: false, reason: lexed };
  if (/[$\\]/.test(sql)) return { ok: false, reason: 'uses $ or a backslash, which is not allowed' };
  if (/(^|[^a-z0-9_])(e|u&|b|x|n)'/i.test(code(sql)))
    return { ok: false, reason: "uses an E'', U&'', B'', X'' or N'' string, which is not allowed" };
  const c = code(sql);
  if (/"/.test(c)) return { ok: false, reason: 'uses a quoted name, which is not allowed' };
  let depth = 0;
  for (const ch of c) { depth += ch === '(' ? 1 : ch === ')' ? -1 : 0; if (depth < 0) return { ok: false, reason: 'closes a bracket it did not open' }; }
  if (depth) return { ok: false, reason: 'leaves a bracket open' };
  if (c.includes(';')) return { ok: false, reason: 'more than one statement' };
  // An array literal is allowed (rpt_aggregate's dimensions: array['job_profile']); a subscript is not, since x[1].fn is
  // one more way to call fn (review of #435). Every [ must open an ARRAY[...] constructor.
  // "array" after a dot or as an alias is a column name, so s.array[1] would be a subscript: refuse both forms.
  if ([...c.matchAll(/\[/g)].some((m) => !/\barray\s*$/i.test(c.slice(0, m.index)) || /\.\s*array\s*$/i.test(c.slice(0, m.index)))
      || /\]\s*[[.]/.test(c) || /\bas\s+array\b/i.test(c))
    return { ok: false, reason: 'uses square brackets other than an array[...] list, which is not allowed' };
  if (!/^\s*\(*\s*(select|with)\b/i.test(c)) return { ok: false, reason: 'not a SELECT query' };
  const bad = c.match(DENY);
  if (bad) return { ok: false, reason: `uses ${bad[1].toUpperCase()}, which is not allowed` };
  const allowed = new Set([...Object.keys(VIEWS), ...REFERENCE]);
  const other = new Set(relations.map((r) => String(r).toLowerCase()).filter((r) => !allowed.has(r)));
  const views = new Set(), functions = new Set();
  const fns = new Set(routines.map((r) => String(r).toLowerCase()));
  // A column of an allowed view may share its name with a table (pay_grade): the word alone does not refuse it, and
  // Postgres' own parser then decides what the query reads (readsOf).
  const cols = new Set(columns.map((x) => String(x).toLowerCase()));
  let reads = 0;
  const spaces = new Set(['pg_catalog', 'information_schema', 'public', 'psa', 'pg_temp', 'pg_toast', ...schemas.map((x) => String(x).toLowerCase())]);
  for (const m of c.matchAll(/([a-z_][a-z0-9_]*)(\s*\.\s*[a-z_][a-z0-9_]*)?(\s*\()?/gi)) {
    const word = m[1].toLowerCase();
    if (m[2] && spaces.has(word))
      return { ok: false, reason: `names the schema ${word}, which is not allowed` };
    if (word.startsWith('pg_') || word === 'information_schema') return { ok: false, reason: `reads ${word}, which is not allowed` };
    const second = m[2] ? m[2].replace(/[\s.]/g, '').toLowerCase() : null;
    if (second && other.has(second) && !cols.has(second)) return { ok: false, reason: `reads ${word}.${second}, which is not one of the people analytics views (rpt_*)` };
    if (m[2] && m[3]) return { ok: false, reason: `calls ${word}${m[2].replace(/\s/g, '')}(), which is not allowed` };
    if (m[3] && !m[2]) {
      if (Object.hasOwn(RPT_FUNCTIONS, word)) { functions.add(word); reads++; continue; }
      if (SAFE_FUNCTIONS.has(word) || KEYWORDS.has(word)) continue;
      return { ok: false, reason: `calls ${word}(), which is not one of the allowed functions` };
    }
    if (Object.hasOwn(VIEWS, word) || REFERENCE.includes(word)) { views.add(word); reads++; }
    else if (other.has(word) && !cols.has(word)) return { ok: false, reason: `reads ${word}, which is not one of the people analytics views (rpt_*)` };
  }
  // x.fn and (expr).fn are fn(x) in Postgres, for any one-argument function, catalog ones included (ts_stat runs its
  // text argument as a query; lo_create writes). Catalog functions are pinned, so readsOf cannot see them: the second
  // part of every dotted name must not name a function, unless it is a column of an allowed relation in DOT_SAFE.
  // Whatever stands before the dot (a name, a bracket, a subscript, a literal), so every ".name" is checked.
  for (const m of c.matchAll(/\.\s*([a-z_][a-z0-9_]*)/gi)) {
    const second = m[1].toLowerCase();
    if ((fns.has(second) || second.startsWith('pg_')) && !(cols.has(second) && DOT_SAFE.has(second)))
      return { ok: false, reason: `uses .${second}, which calls ${second}(), and that is not allowed` };
  }
  if (!views.size && !functions.size) return { ok: false, reason: 'reads none of the people analytics views' };
  // A cap on view and function mentions bounds the joins one question can build (a 5 s statement timeout backs it).
  if (reads > MAX_READS) return { ok: false, reason: `reads the views ${reads} times; at most ${MAX_READS} are allowed in one question` };
  return { ok: true, sql, views: [...views].sort(), functions: [...functions].sort() };
}

/**
 * Run fn(tx) as the person: their sign-in claims and the core_app role, with a time limit. `token` is the claims of
 * the token the calling layer verified (mcp/act/claims.mjs forwards iss, aud, amr and the sign-in time: the
 * database's sign-in policy, SEC-016, reads them); a caller with none is a development harness. Not a read-only
 * transaction: SEC-008 logs every read of pay and other sensitive data in the same transaction. The guard keeps the
 * statement to one SELECT with no writing function, and core_app's grants and row security decide the rest.
 */
/** The question as a claims value: no NUL (jsonb refuses \u0000) and cut by code point, so no emoji is split in two. */
const cleanPurpose = (q) => Array.from(String(q).replace(/\u0000/g, '').replace(/[\uD800-\uDFFF]/gu, '')).slice(0, 200).join('');

export async function asPerson(db, person_id, fn, { login = null, via_agent = null, task = null, purpose = null, sub: given = null, token = null, signed_in_at = null } = {}) {
  if (login != null && !/^[a-z_][a-z0-9_]*$/.test(login)) throw new Error('login must be a plain role name');
  return db.transaction(async (tx) => {
    // A server that signed the person in passes their token subject (`sub`); a server login cannot read person
    // rows before the claims are set. Otherwise it is looked up (the PGlite tests run as the owner).
    const sub = given ?? (await tx.query('select auth_user_id from person where id = $1', [person_id])).rows[0]?.auth_user_id;
    if (!sub) throw new Error('that person has no sign-in');
    // An agent asking on the person's behalf says so: the SEC-010 wall and rpt_aggregate suppression key off it.
    await tx.query("select set_config('request.jwt.claims', $1, true)",
      [JSON.stringify(sessionClaims(sub, { token, signed_in_at, via_agent,
        extra: { channel: 'ai-009', ...(purpose ? { purpose: cleanPurpose(purpose) } : {}), ...(via_agent ? { task } : {}) } }))]);
    // Production connects as a non-superuser login, so session_user checks (core_writer_kind, pg_has_role) never see
    // an owner; the PGlite test database has only its default user.
    if (login) await tx.exec(`set local session authorization ${login}`);
    await tx.exec("set local role core_app; set local statement_timeout = '5s'; set local idle_in_transaction_session_timeout = '10s'");
    // One identity: a given sub must be the sign-in of person_id, or nothing runs (review of #561).
    if (person_id != null) {
      const me = (await tx.query('select core_person_id() as id')).rows[0]?.id;
      if (me !== person_id) throw new Error('the sign-in does not belong to that person');
    }
    return fn(tx);
  });
}

/** Comments for the views a query read, and the metric definitions whose source names one of them or an as-of function. */
export async function describe(db, names) {
  const views = [];
  for (const name of names.filter((n) => Object.hasOwn(VIEWS, n) || REFERENCE.includes(n))) {
    const cols = (await db.query(`select a.attname as name, col_description(a.attrelid, a.attnum) as comment
      from pg_attribute a where a.attrelid = $1::regclass and a.attnum > 0 and not a.attisdropped order by a.attnum`, [name])).rows;
    const comment = (await db.query('select obj_description($1::regclass, \'pg_class\') as c', [name])).rows[0].c;
    views.push({ name, comment, columns: cols.filter((c) => !HIDDEN_COLUMNS[name]?.includes(c.name)) });
  }
  const metrics = (await db.query('select code, name, definition, formula, source, unit from rpt_metric order by code')).rows
    .filter((m) => names.some((n) => m.source.includes(n)));
  return { views, metrics };
}

const nameCache = new WeakMap();
/** Every table and view name, and every function name outside pg_catalog, for the guard. */
async function relationNames(db) {
  if (!nameCache.has(db)) {
    const relations = (await db.query(`select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where c.relkind in ('r', 'v', 'm', 'p', 'f') and n.nspname not in ('pg_catalog', 'information_schema')`)).rows.map((r) => r.relname);
    // every function name, catalog ones included: a dotted name x.fn calls fn(x) (see guardQuestionSql)
    const routines = (await db.query('select distinct proname from pg_proc')).rows.map((r) => r.proname);
    const schemas = (await db.query('select nspname from pg_namespace')).rows.map((r) => r.nspname);
    const columns = (await db.query(`select distinct a.attname from pg_attribute a join pg_class c on c.oid = a.attrelid
      join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relname = any($1) and a.attnum > 0
      and not a.attisdropped`, [[...Object.keys(VIEWS), ...REFERENCE]])).rows.map((r) => r.attname);
    nameCache.set(db, { relations, routines, schemas, columns });
  }
  return nameCache.get(db);
}

/** The prompt for the text_to_sql model: the views, their comments, the metric definitions and the rules. */
export function promptFor(question, { views, metrics, aggregate = false, agent = false }) {
  const schema = views.map((v) => `${v.name}: ${v.comment ?? ''}\n${v.columns.map((c) => `  ${c.name}: ${c.comment ?? ''}`).join('\n')}`).join('\n\n');
  const defs = metrics.map((m) => `${m.code} (${m.name}): ${m.definition} Formula: ${m.formula} over ${m.source}.`).join('\n');
  return {
    system: `You write one PostgreSQL SELECT over these people analytics views and nothing else.
Use the metric formulas below for the measures they define. Do not invent columns. Use no other table or function.
Rows the person cannot see are already left out, so never filter on who is asking.${aggregate ? `
${agent ? 'This is an agent session: never read rows about people. For any count, FTE, length of service or average base pay, call rpt_aggregate.' : 'For a total or average beyond the rows the person can see (across the whole company, say), call rpt_aggregate instead of adding up rows.'}
rpt_aggregate(metric, dimensions, filters, as_of) returns (dimension_1, dimension_2, people, value, suppressed), with a (total) row last. metric: 'headcount', 'fte', 'length_of_service' or 'average_base_pay'. dimensions: up to two of array['worker_type', 'company', 'cost_center', 'location', 'supervisory_org', 'job_profile', 'pay_grade'] (labels are codes). filters, as '{"company": "CODE"}'::jsonb, are refused unless the person sees every row${agent ? ', so never use them here' : ''}. as_of: today or the last day of a past month. Example: select dimension_1 as job_profile, people, value from rpt_aggregate('average_base_pay', array['job_profile']). A suppressed row is a group too small to show; never work out its value.` : ''}
If the question cannot be answered from these views, reply with OUT_OF_SCOPE and one sentence saying why.
Reply with the SQL in a \`\`\`sql fence.

${schema}

Metrics:
${defs}`,
    user: question,
  };
}

const out = (status, rest) => ({ status, ...rest });

/** A question about what the rules say rather than about people figures. */
// Narrow on purpose: "eligible" or "rules for" also start real figure questions ("How many people are eligible for
// retirement?"), so only policy, handbook, entitlement and "am I allowed" wording counts.
export const isPolicyQuestion = (q) => /\b(polic(y|ies)|handbook|entitle(d|ment|ments)?|(am i|are we|is (he|she|it)|are they) allowed)\b/i.test(String(q ?? ''));
export const POLICY_REASON = 'This tool answers questions about people figures. Policy questions need the policy text with its paragraphs, and none is loaded yet, so I cannot answer that here.';

/** Whether SEC-050's rpt_aggregate exists in this database (core 0057). */
const aggCache = new WeakMap();
export async function hasAggregate(db) {
  if (!aggCache.has(db)) aggCache.set(db, (await db.query("select to_regprocedure('rpt_aggregate(text,text[],jsonb,date)') is not null as ok")).rows[0].ok);
  return aggCache.get(db);
}

/** The latest date literal in the arguments of a call to fn, as 'YYYY-MM-DD', or null. */
function callDate(sql, fn) {
  let latest = null;
  for (const m of sql.matchAll(new RegExp(`\\b${fn}\\s*\\(([^()]*)\\)`, 'gi')))
    for (const d of m[1].matchAll(/'(\d{4}-\d{2}-\d{2})'/g)) if (!latest || d[1] > latest) latest = d[1];
  return latest ? new Date(`${latest}T00:00:00Z`) : null;
}

/**
 * What the query reads, by Postgres' own parser: it is created as a temporary view (never run) in a transaction that
 * is always rolled back, and the view's dependencies are read from pg_depend. Built-in catalog functions are pinned
 * and not recorded there, so any function found is a database function. Returns a reason to refuse, or null.
 */
export async function readsOf(db, sql) {
  let found = [], error = null;
  await db.transaction(async (tx) => {
    try {
      await tx.exec(`create temporary view ask_probe as ${sql}`);
      found = (await tx.query(`select case when d.refclassid = 'pg_class'::regclass then 'rel' else 'fn' end as kind,
          coalesce(c.relname, p.proname) as name, coalesce(cn.nspname, pn.nspname) as schema
        from pg_depend d join pg_rewrite w on w.oid = d.objid join pg_class v on v.oid = w.ev_class
        left join pg_class c on d.refclassid = 'pg_class'::regclass and c.oid = d.refobjid
        left join pg_namespace cn on cn.oid = c.relnamespace
        left join pg_proc p on d.refclassid = 'pg_proc'::regclass and p.oid = d.refobjid
        left join pg_namespace pn on pn.oid = p.pronamespace
        where d.classid = 'pg_rewrite'::regclass and v.relname = 'ask_probe' and v.relpersistence = 't'
          and d.refclassid in ('pg_class'::regclass, 'pg_proc'::regclass) and d.refobjid <> v.oid
        union all
        select 'op', o.oprname, n.nspname from pg_depend d join pg_rewrite w on w.oid = d.objid join pg_class v on v.oid = w.ev_class
          join pg_operator o on d.refclassid = 'pg_operator'::regclass and o.oid = d.refobjid
          join pg_namespace n on n.oid = o.oprnamespace
        where d.classid = 'pg_rewrite'::regclass and v.relname = 'ask_probe' and v.relpersistence = 't'`)).rows;
    } catch (e) { error = String(e.message).split('\n')[0]; }
    await tx.rollback();
  }).catch((e) => { if (!/rollback/i.test(e.message)) error ??= String(e.message).split('\n')[0]; });
  if (error) return `could not be read by the database: ${error}`;
  const allowed = new Set([...Object.keys(VIEWS), ...REFERENCE]);
  for (const x of found) {
    if (x.kind === 'rel' && !(x.schema === 'public' && allowed.has(x.name))) return `reads ${x.schema}.${x.name}, which is not one of the people analytics views (rpt_*)`;
    if (x.kind === 'fn' && !(x.schema === 'public' && Object.hasOwn(RPT_FUNCTIONS, x.name))) return `calls ${x.schema}.${x.name}(), which is not allowed`;
    // an operator outside pg_catalog runs a database function that pg_depend records against the operator only
    if (x.kind === 'op' && x.schema !== 'pg_catalog') return `uses the operator ${x.schema}.${x.name}, which is not allowed`;
  }
  return null;
}

/**
 * Answer a question as the person. Give `sql` (saved or written by the person) or `model`, an async function taking
 * { system, user } and returning the reply text; the model is used only when the text_to_sql class has a tier.
 */
export async function answer(db, { person_id, question, sql = null, model = null, config, env, login = null, via_agent = null, task = null, sub = null, token = null, signed_in_at = null } = {}) {
  let route_ = null;
  // Policy questions want cited paragraphs, and no policy text is loaded yet: say so rather than let a model guess
  // an answer from the people views.
  if (sql == null && isPolicyQuestion(question)) return out('out_of_scope', { question, kind: 'policy', reason: POLICY_REASON, model: null });
  if (sql == null) {
    route_ = route('text_to_sql', { config, env });
    if (route_.off || !model)
      return out('out_of_scope', { question, reason: 'No model is switched on for questions. Pick a saved question or write the SQL.', model: null });
    const aggregate = await hasAggregate(db);
    const all = await describe(db, via_agent ? AGENT_READS : [...Object.keys(VIEWS), ...REFERENCE]);
    const reply = String(await model(promptFor(question, { ...all, aggregate, agent: !!via_agent })) ?? '');
    if (/OUT_OF_SCOPE/.test(reply))
      return out('out_of_scope', { question, reason: reply.replace(/[\s\S]*OUT_OF_SCOPE[:\s-]*/, '').trim() || 'The people analytics views cannot answer this.', model: { tier: route_.tier, model: route_.model } });
    sql = extractSql(reply);
  }
  const names = await relationNames(db);
  const g = guardQuestionSql(sql, names.relations, names.routines, names.schemas, names.columns);
  const model_ = route_ ? { tier: route_.tier, model: route_.model } : null;
  if (!g.ok) return out('out_of_scope', { question, sql, reason: `The query was not run: it ${g.reason}.`, model: model_ });
  const parsed = await readsOf(db, g.sql);
  if (parsed) return out('out_of_scope', { question, sql: g.sql, reason: `The query was not run: it ${parsed}.`, model: model_ });
  // SEC-050: what an agent reads goes into model context, so an agent session never reads rows about people, even
  // ones the person may see. People figures come from rpt_aggregate, which suppresses small groups for agents.
  const personRows = [...g.views, ...g.functions].filter((x) => !AGENT_READS.includes(x) && x !== 'rpt_annualise');
  if (via_agent && personRows.length)
    return out('out_of_scope', { question, sql: g.sql, reason: `The query was not run: in an agent session people figures come from ${AGGREGATE} (SEC-050), and ${personRows.join(', ')} ${personRows.length === 1 ? 'has' : 'have'} a row per person.`, model: model_ });

  const named = [...new Set([...g.views, ...g.functions.filter((f) => RPT_FUNCTIONS[f]), ...g.functions.map((f) => FUNCTION_VIEWS[f]).filter(Boolean)])];
  const run = await asPerson(db, person_id, async (tx) => {
    const who = async () => (await tx.query("select current_user as u, current_setting('request.jwt.claims', true) as c")).rows[0];
    const before = await who();
    const r = await tx.query(`select * from (${g.sql}) as answer limit ${MAX_ROWS + 1}`);
    // Defence in depth: the query must not have changed who it ran as. If it did, nothing it returned is used.
    const after = await who();
    if (after.u !== before.u || after.c !== before.c) throw new Error('the query changed who it runs as, so its result was discarded');
    const visible = {}, dates = {};
    for (const v of g.views.filter((v) => Object.hasOwn(VIEWS, v))) {
      const col = VIEWS[v];
      const s = (await tx.query(`select count(*)::int as n${col ? `, max(${col})::date as d` : ''} from ${v}`)).rows[0];
      visible[v] = s.n;
      dates[v] = col ? s.d : (await tx.query('select current_date as d')).rows[0].d;
    }
    for (const v of g.views.filter((v) => !Object.hasOwn(VIEWS, v))) dates[v] = (await tx.query('select current_date as d')).rows[0].d;
    // An as-of function reads the date it is given: the newest date column in the result, else the latest date
    // written in its call, else today (current_date or an expression).
    for (const f of g.functions.filter((f) => RPT_FUNCTIONS[f])) {
      if (r.fields.some((x) => x.name === RPT_FUNCTIONS[f])) dates[f] = r.rows.reduce((d, row) => (row[RPT_FUNCTIONS[f]] > d ? row[RPT_FUNCTIONS[f]] : d), null);
      dates[f] ??= callDate(g.sql, f) ?? (await tx.query('select current_date as d')).rows[0].d;
    }
    return { rows: r.rows, columns: r.fields.map((f) => f.name), visible, dates };
  }, { login, via_agent, task, purpose: question, sub, token, signed_in_at }).catch((e) => ({ error: e.message }));
  // rpt_aggregate's own refusals (a filter or a second dimension for a suppressed reader, the daily budget) are
  // answers to show as they are, never to retry another way.
  if (run.error && /^rpt_aggregate: /.test(run.error))
    return out('out_of_scope', { question, sql: g.sql, reason: `I cannot answer that this way: ${run.error.replace(/^rpt_aggregate: /, '')}.`, model: model_ });
  if (run.error) return out('out_of_scope', { question, sql: g.sql, reason: `The query failed: ${run.error}`, model: model_ });

  const { views, metrics } = await describe(db, named);
  const ds = Object.values(run.dates).filter(Boolean).map((d) => new Date(d));
  const data_date = ds.length ? new Date(Math.max(...ds)).toISOString().slice(0, 10) : null;
  const truncated = run.rows.length > MAX_ROWS;
  const rows = run.rows.slice(0, MAX_ROWS);
  const notes = Object.entries(run.visible).map(([v, n]) => `${v}: you can see ${n} row${n === 1 ? '' : 's'}; the figures cover only those.`);
  if (truncated) notes.push(`Only the first ${MAX_ROWS} rows are shown.`);
  if (g.functions.includes(AGGREGATE)) {
    notes.push(`${AGGREGATE} covers everyone you may have totals for, not only the rows you can see. Unless you can see every row, groups under 5 people are hidden, values carry a little noise and pay is rounded to the thousand (SEC-050). Each call counts toward a daily limit.`);
    const hidden = rows.filter((r) => r.suppressed === true).length;
    if (hidden) notes.push(`${hidden} group${hidden === 1 ? ' is' : 's are'} too small to show and ${hidden === 1 ? 'is' : 'are'} left blank.`);
  }

  // Pay asked for and none visible: say so rather than show an empty or null figure as if it were the answer.
  // A pay column read and either no rows, or an output column that is empty in every row and is not a view's own
  // non-pay column (an aggregate of pay the person cannot see comes back null).
  const payAsked = PAY_COLUMNS.some((c) => new RegExp(`\\b${c}\\b`, 'i').test(g.sql));
  const nonPay = new Set(views.flatMap((v) => v.columns.map((c) => c.name)).filter((c) => !PAY_COLUMNS.includes(c)));
  const emptyPay = run.columns.some((c) => !nonPay.has(c) && rows.every((r) => r[c] == null));
  if (payAsked && (!rows.length || emptyPay))
    return out('cannot_see', { question, sql: g.sql, views, metrics, data_date, visible: run.visible, rows: [], columns: run.columns,
      reason: 'I cannot see that: your access does not show pay for the people this question is about.', notes, model: model_ });
  if (!rows.length) notes.push('No rows you can see match the question.');
  if (!data_date) notes.push('No dated rows were read, so there is no data date.');
  return out('answered', { question, sql: g.sql, views, metrics, data_date, visible: run.visible, rows, columns: run.columns, notes, model: model_ });
}

/** What to store for a saved question: the question and the SQL that answered it. */
export function saveQuestion(result, { person_id, saved_at = new Date().toISOString() } = {}) {
  if (result.status === 'out_of_scope' || !result.sql) throw new Error('only an answered question can be saved');
  return { question: result.question, sql: result.sql, views: result.views.map((v) => v.name), saved_by: person_id, saved_at };
}

/** Rerun a saved question as any person: the stored SQL runs again under their access, with no model call. */
export const rerun = (db, person_id, saved, opts = {}) => answer(db, { ...opts, person_id, question: saved.question, sql: saved.sql, model: null });
