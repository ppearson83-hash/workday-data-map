// AI-NL2SQL guard: model output is untrusted. Read-only SELECT only, in layers.
//   guardSql(text)       text checks the Worker and the browser both run: one statement, starts with SELECT/WITH/FROM,
//                        no write or settings keyword, no file, network or dynamic-SQL function, and only
//                        unnest/range/generate_series as a table function after FROM or JOIN.
//   checkTables(names, views)  the browser's parser gate: DuckDB-WASM's getTableNames (its own parser) must name only
//                        the map's views (a quoted file or URL used as a table shows up here), and prepare() must
//                        accept it as one statement that binds. app.js vetSql runs both before anything executes.
//   checkParsed(json, views)  the same gate on json_serialize_sql output (only SELECT serialises), for evals/nl2sql,
//                        where DuckDB has its json extension; the browser does not load extensions (SEC-013).
// Published to the site (pipeline/publish.json) and bundled into the Worker (nl2sql/server.mjs).

export const MAX_SQL = 8000;
const DENY_WORDS = /\b(attach|detach|copy|export|import|install|load|pragma|set|reset|create|insert|update|delete|drop|alter|call|checkpoint|vacuum|begin|commit|rollback|truncate|grant|revoke|use|summarize|describe|show)\b/i;
const DENY_FN = /^(read_.*|.*_scan|glob|getenv|query|query_table|sniff_csv|parquet_.*|iceberg_.*|delta_.*|duckdb_.*|pragma_.*|which_secret|load_.*|current_setting)$/i;
const TABLE_FNS = new Set(['unnest', 'range', 'generate_series']);

// Take the SQL out of a model reply: the first ```sql fence if any, else the whole text.
export function extractSql(text) {
  const s = String(text ?? '');
  const m = s.match(/```(?:sql|duckdb)?\s*\n?([\s\S]*?)```/i);
  return (m ? m[1] : s).trim();
}

// Blank out string literals, quoted identifiers and comments so keyword checks only see SQL.
function code(sql) {
  return sql.replace(/'(?:[^']|'')*'|"(?:[^"]|"")*"|--[^\n]*|\/\*[\s\S]*?\*\//g, (m) => (m.startsWith('"') ? 'x' : ' '));
}

export function guardSql(raw) {
  let sql = String(raw ?? '').trim().replace(/;\s*$/, '').trim();
  if (!sql) return { ok: false, sql, reason: 'empty' };
  if (sql.length > MAX_SQL) return { ok: false, sql, reason: 'too long' };
  const c = code(sql);
  if (c.includes(';')) return { ok: false, sql, reason: 'more than one statement' };
  if (!/^\s*\(*\s*(select|with|from)\b/i.test(c)) return { ok: false, sql, reason: 'not a SELECT query' };
  const w = c.match(DENY_WORDS);
  if (w) return { ok: false, sql, reason: `uses ${w[1].toUpperCase()}, which is not allowed` };
  for (const m of c.matchAll(/\b([a-z_][a-z0-9_]*)\s*\(/gi))
    if (DENY_FN.test(m[1])) return { ok: false, sql, reason: `uses ${m[1]}(), which is not allowed` };
  for (const m of c.matchAll(/\b(from|join|lateral)\s+([a-z_][a-z0-9_.]*)\s*\(/gi))
    if (!TABLE_FNS.has(m[2].toLowerCase())) return { ok: false, sql, reason: `reads from ${m[2]}(), which is not allowed` };
  // a quoted string where a table goes is a file or URL read (DuckDB replacement scan); checkParsed catches the rest
  if (/\b(from|join)\s*\(?\s*'/i.test(sql.replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, ' '))) return { ok: false, sql, reason: 'reads a file or URL' };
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

// json: the parsed result of `select json_serialize_sql(<sql>)`. views: the allowed view names.
export function checkParsed(json, views) {
  if (!json || json.error) return { ok: false, reason: json?.error_message || 'DuckDB could not parse it as a SELECT' };
  if (!Array.isArray(json.statements) || json.statements.length !== 1) return { ok: false, reason: 'more than one statement' };
  const allowed = new Set(views.map((v) => v.toLowerCase()));
  const ctes = new Set(), tables = [], fns = [];
  (function walk(o) {
    if (Array.isArray(o)) { for (const v of o) walk(v); return; }
    if (!o || typeof o !== 'object') return;
    if (o.cte_map?.map) for (const m of o.cte_map.map) ctes.add(String(m.key).toLowerCase());
    if (o.type === 'BASE_TABLE') tables.push(o);
    if (o.type === 'TABLE_FUNCTION') fns.push(String(o.function?.function_name ?? '').toLowerCase());
    if (o.class === 'FUNCTION' && o.function_name) {
      const n = String(o.function_name);
      if (DENY_FN.test(n)) fns.push(n.toLowerCase());
    }
    for (const v of Object.values(o)) walk(v);
  })(json.statements);
  for (const t of tables) {
    const n = String(t.table_name).toLowerCase();
    if (t.schema_name || t.catalog_name) return { ok: false, reason: `reads ${t.catalog_name || t.schema_name}.${t.table_name}, outside the map` };
    if (!allowed.has(n) && !ctes.has(n)) return { ok: false, reason: `reads ${t.table_name}, which is not one of the map's views` };
  }
  for (const f of fns) if (!TABLE_FNS.has(f)) return { ok: false, reason: `uses ${f}(), which is not allowed` };
  return { ok: true };
}
