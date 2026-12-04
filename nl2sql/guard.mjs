// AI-032 guard: model output is untrusted. Read-only SELECT only, in layers.
//   guardSql(text)       text checks the Worker and the browser both run: one statement, starts with SELECT/WITH/FROM,
//                        no $ and no quoted function names (either could hide a call from these checks),
//                        no write or settings keyword, no file, network or dynamic-SQL function, and only
//                        unnest/range/generate_series as a table function after FROM or JOIN.
//   checkTables(names, views)  the browser's parser gate: DuckDB-WASM's getTableNames (its own parser) must name only
//                        the map's views (a quoted file or URL used as a table shows up here), and prepare() must
//                        accept it as one statement that binds. app.js vetSql runs both before anything executes.
//   evals/nl2sql/run.py runs the same two gates with Python DuckDB (get_table_names, EXPLAIN), so CI tests what the
//   browser does.
// Published to the site (pipeline/publish.json) and bundled into the Worker (nl2sql/server.mjs).

export const MAX_SQL = 8000;
const DENY_WORDS = /\b(attach|detach|copy|export|import|install|load|pragma|set|reset|create|insert|update|delete|drop|alter|call|checkpoint|vacuum|begin|commit|rollback|truncate|grant|revoke|use|summarize|describe|show)\b/i;
const DENY_FN = /^(read_.*|.*_scan|glob|getenv|query|query_table|sniff_csv|parquet_.*|iceberg_.*|delta_.*|duckdb_.*|pragma_.*|which_secret|load_.*|current_setting|test_.*|sql_auto_complete|json_execute_serialized_sql|repeat_row|summary)$/i;
const TABLE_FNS = new Set(['unnest', 'range', 'generate_series']);

// Take the SQL out of a model reply: the first ```sql fence if any, else the whole text.
export function extractSql(text) {
  const s = String(text ?? '');
  const m = s.match(/```(?:sql|duckdb)?\s*\n?([\s\S]*?)```/i);
  return (m ? m[1] : s).trim();
}

// Blank out string literals, quoted identifiers and comments so keyword checks only see SQL.
function code(sql) {
  return sql.replace(/'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n\r]*|\/\*[\s\S]*?\*\//g, (m) => (m.startsWith('"') ? 'x' : ' '));
}

export function guardSql(raw) {
  let sql = String(raw ?? '').trim().replace(/;\s*$/, '').trim();
  if (!sql) return { ok: false, sql, reason: 'empty' };
  if (sql.length > MAX_SQL) return { ok: false, sql, reason: 'too long' };
  // dollar-quoted strings ($$...$$, $tag$...$tag$) and quoted function names would hide a call from the checks below
  if (sql.includes('$')) return { ok: false, sql, reason: 'uses $ (dollar quoting or parameters), which is not allowed' };
  if (/"(?:[^"]|"")*"\s*\(/.test(sql.replace(/'(?:[^']|'')*'/g, ' '))) return { ok: false, sql, reason: 'calls a quoted function name' };
  const c = code(sql);
  if (/\b(information_schema|pg_catalog|sqlite_master|system|temp)\s*\./i.test(c)) return { ok: false, sql, reason: 'reads catalog tables outside the map' };
  if (c.includes(';')) return { ok: false, sql, reason: 'more than one statement' };
  if (!/^\s*\(*\s*(select|with|from)\b/i.test(c)) return { ok: false, sql, reason: 'not a SELECT query' };
  const w = c.match(DENY_WORDS);
  if (w) return { ok: false, sql, reason: `uses ${w[1].toUpperCase()}, which is not allowed` };
  for (const m of c.matchAll(/\b([a-z_][a-z0-9_]*)\s*\(/gi))
    if (DENY_FN.test(m[1])) return { ok: false, sql, reason: `uses ${m[1]}(), which is not allowed` };
  for (const m of c.matchAll(/\b(from|join|lateral)\s+([a-z_][a-z0-9_.]*)\s*\(/gi))
    if (!TABLE_FNS.has(m[2].toLowerCase())) return { ok: false, sql, reason: `reads from ${m[2]}(), which is not allowed` };
  // a quoted string where a table goes is a file or URL read (DuckDB replacement scan); checkParsed catches the rest
  // (comments are dropped in the same single pass that keeps strings, so a '--' inside a string cannot hide the rest)
  if (/\b(from|join)\s*\(?\s*'/i.test(sql.replace(/'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n\r]*|\/\*[\s\S]*?\*\//g, (m) => (m[0] === "'" || m[0] === '"' ? m : ' ')))) return { ok: false, sql, reason: 'reads a file or URL' };
  return { ok: true, sql };
}

// names: what DuckDB's parser says the query reads (conn.getTableNames); CTE names are not in it.
export function checkTables(names, views) {
  const allowed = new Set(views.map((v) => v.toLowerCase()));
  for (const n of names) {
    const t = String(n).toLowerCase();
    if (!allowed.has(t)) return { ok: false, reason: `reads ${n}, which is not one of the map's views` };
  }
  return { ok: true };
}
