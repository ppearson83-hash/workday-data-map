#!/usr/bin/env node
// JavaScript twin of health/runner.py: run a health pack against an async `call(tool, args) -> {total, rows, next_cursor}`.
// Same semantics as runner.py, check by check (tests/test_health_conformance.py runs both on every fixture).
// Stdlib only. Format: health/README.md. Used server-side by the Tenant health page (health/server.mjs).
import { createHash } from 'node:crypto';
import { pyErr, pyEq, pyIn, pyTruthy, pyFloat, pyInt, pyStr, pyRound, isoDateOrdinal, isoFromOrdinal, unicodeDigitsInt } from './pycompat.mjs';

export const MAX_ROWS = 2000;

/** Thrown by `call` when a tool is not available (gives status 'skipped'). */
export class Unavailable extends Error { constructor(msg) { super(msg); this.name = 'Unavailable'; } }

/** The join query has more rows than max_rows: matching against part of it would give wrong results. */
const joinTruncated = (msg) => pyErr('JoinTruncated', msg);
/** A fail_when check read fewer rows than the population has (max_rows): the failing count would be a lower bound. */
const populationTruncated = (msg) => pyErr('PopulationTruncated', msg);

const keyOf = (obj, k) => { if (!Object.hasOwn(obj, k)) throw pyErr('KeyError', `'${k}'`); return obj[k]; };
const get = (row, k) => {
  if (row === null || typeof row !== 'object' || Array.isArray(row)) throw pyErr('AttributeError', "object has no attribute 'get'");
  return Object.hasOwn(row, k) ? row[k] : null;
};
const isoDate = (v) => isoDateOrdinal(Array.from(pyStr(v)).slice(0, 10).join(''));

// Python's `in` on str compares code points; String.includes compares UTF-16 units (a lone surrogate could match half a pair)
const cpIncludes = (t, w) => {
  const T = Array.from(t), W = Array.from(w);
  outer: for (let i = 0; i + W.length <= T.length; i++) { for (let j = 0; j < W.length; j++) if (T[i + j] !== W[j]) continue outer; return true; }
  return false;
};
const texts = (v) => (Array.isArray(v) ? v : [v])
  .map((x) => (x !== null && typeof x === 'object' && !Array.isArray(x) ? (Object.hasOwn(x, 'descriptor') ? x.descriptor : null) : x))
  .filter((x) => typeof x === 'string');

export function matches(row, rule, asOf) {
  if (rule === null || typeof rule !== 'object' || Array.isArray(rule)) throw pyErr('TypeError', 'rule must be an object');
  if (Object.hasOwn(rule, 'all')) return rule.all.every((r) => matches(row, r, asOf));
  if (Object.hasOwn(rule, 'any')) return rule.any.some((r) => matches(row, r, asOf));
  get(row, ''); // Python looks up row.get before rule["field"]
  const v = get(row, keyOf(rule, 'field')), op = keyOf(rule, 'op'), want = Object.hasOwn(rule, 'value') ? rule.value : null;
  const empty = v === null || v === '' || (Array.isArray(v) && v.length === 0);
  if (op === 'empty') return empty;
  if (op === 'not_empty') return !empty;
  if (op === 'eq') return pyEq(v, want);
  if (op === 'ne') return !pyEq(v, want);
  if (op === 'in') return pyIn(v, want);
  if (op === 'not_in') return !pyIn(v, want);
  if (op === 'text_contains' || op === 'text_not_contains') { // a string, or an instance's descriptor (any item of a list)
    if (typeof want !== 'string' || want === '') throw pyErr('ValueError', 'text_contains needs a non-empty string value');
    const ts = texts(v); // no text at all (empty, an instance with no descriptor): neither op holds
    const hit = ts.some((t) => cpIncludes(t, want));
    return ts.length > 0 && (op === 'text_contains' ? hit : !hit);
  }
  if (empty) return false;
  if (op === 'gt') return pyFloat(v) > pyFloat(want);
  if (op === 'lt') return pyFloat(v) < pyFloat(want);
  if (op === 'older_than_days') { const a = isoDate(asOf), b = isoDate(v); return a - b > pyInt(want); }
  if (op === 'has_id') { const w = joinKeys(want); return [...joinKeys(v)].some((k) => w.has(k)); }
  if (op === 'shares_id_with') { const w = joinKeys(get(row, want)); return [...joinKeys(v)].some((k) => w.has(k)); }
  throw pyErr('ValueError', `unknown op ${op}`);
}

const TOKEN = /\{\{as_of(?:-(\p{Nd}+)d)?\}\}/gu;

/** Fill {{as_of}} and {{as_of-30d}} tokens in string args with ISO dates relative to the run date (as runner.py render). */
export function render(args, asOf) {
  const d0 = isoDate(asOf);
  const fill = (v) => {
    if (typeof v === 'string') return v.replace(TOKEN, (_, n) => {
      const days = n ? unicodeDigitsInt(n) : 0;
      if (days > 999999999) throw pyErr('OverflowError', 'days out of range');
      return isoFromOrdinal(d0 - days);
    });
    if (v && typeof v === 'object' && !Array.isArray(v)) {  // nested args, e.g. tenant_run_report params
      const o = {};
      for (const [k, x] of Object.entries(v)) Object.defineProperty(o, k, { value: fill(x), enumerable: true, writable: true, configurable: true });
      return o;
    }
    return v;
  };
  const out = {};
  for (const [k, v] of Object.entries(args)) out[k] = fill(v);
  return out;
}

async function rows(call, q, maxRows) {
  let args = { ...keyOf(q, 'args'), limit: 200 };
  let out = [], total = null;
  for (;;) {
    const page = await call(keyOf(q, 'tool'), args);
    total = total === null ? keyOf(page, 'total') : total;
    out = out.concat(keyOf(page, 'rows'));
    if (!pyTruthy(page.next_cursor ?? null) || out.length >= maxRows) return [total, out.slice(0, maxRows)];
    args = { ...q.args, limit: 200, cursor: page.next_cursor };
  }
}

// Join key of one value (as runner.py _key): an instance {descriptor, id} counts by its id; strings and numbers are typed.
function joinKey(v) {
  if (v !== null && typeof v === 'object' && !Array.isArray(v)) v = Object.hasOwn(v, 'id') ? v.id : null;
  if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null;
  if (typeof v === 'string') return 's:' + v;
  if (typeof v === 'number') return 'n:' + (Number.isInteger(v) ? BigInt(v).toString() : pyStr(v));
  return null;
}
const joinKeys = (v) => new Set((Array.isArray(v) ? v : [v]).map(joinKey).filter((k) => k !== null));

function joinSpec(j) {
  const isObj = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);
  const ok = isObj(j) && isObj(j.query ?? null) && typeof j.query.tool === 'string' && isObj(j.query.args ?? null);
  let on = ok ? (Object.hasOwn(j, 'on') ? j.on : null) : null;
  if (typeof on === 'string') on = [on, on];
  const how = ok ? (Object.hasOwn(j, 'how') ? j.how : 'inner') : null, prefix = ok ? (Object.hasOwn(j, 'prefix') ? j.prefix : 'j_') : null;
  if (!(ok && Array.isArray(on) && on.length === 2 && on.every((f) => typeof f === 'string')
    && ['inner', 'left', 'anti'].includes(how) && typeof prefix === 'string' && prefix !== '')) {
    throw pyErr('ValueError', 'join needs query {tool, args}, on [left, right], how inner|left|anti, non-empty prefix string');
  }
  return [j.query, on[0], on[1], how, prefix];
}

async function join(rowsIn, chk, call, asOf) {
  const [q, lf, rf, how, prefix] = joinSpec(chk.join);
  const max = Object.hasOwn(chk.join, 'max_rows') ? chk.join.max_rows : Object.hasOwn(chk, 'max_rows') ? chk.max_rows : MAX_ROWS;
  const [total, right] = await rows(call, { ...q, args: render(q.args, asOf) }, max);
  if (!Number.isInteger(total)) throw pyErr('TypeError', `join query total must be an integer, got ${total}`);
  if (total > right.length) throw joinTruncated(`join query has ${total} rows, fetched ${right.length}`);
  const index = new Map();
  right.forEach((r, i) => { for (const k of joinKeys(get(r, rf))) { if (!index.has(k)) index.set(k, []); index.get(k).push(i); } });
  const rule = chk.fail_when ?? null, bad = [];
  for (const row of rowsIn) {
    const hitSet = new Set();
    for (const k of joinKeys(get(row, lf))) for (const i of index.get(k) ?? []) hitSet.add(i);
    const hits = [...hitSet].sort((a, b) => a - b);
    let cands;
    if (how === 'anti') cands = hits.length ? [] : [row];
    else if (hits.length) {
      cands = hits.map((i) => {
        const m = { ...row }; // right rows are objects: get(r, rf) above already refused anything else
        for (const [k, v] of Object.entries(right[i])) Object.defineProperty(m, prefix + k, { value: v, enumerable: true, writable: true, configurable: true });
        return m;
      });
    } else cands = how === 'left' ? [row] : [];
    const hit = cands.find((c) => rule === null || matches(c, rule, asOf));
    if (hit !== undefined) bad.push(hit);
  }
  return bad;
}

// A tenant's own ids and names are never in a pack: the pack says {{tenant:<key>}} and the run fills it from a
// private setting (TH-034, as runner.py). A check whose setting is missing or unsafe is skipped, never guessed.
const TENANT = /\{\{tenant:([a-z0-9_.]+)\}\}/g;
const SETTING = /^(?!\.+$)[A-Za-z0-9_.-]{1,120}$/;  // not "." or "..": a report owner and name are URL path segments
const DESCRIBE = new Set(['id', 'title', 'notes']);
export function tenantKeys(chk) {
  const body = JSON.stringify(Object.fromEntries(Object.entries(chk).filter(([k]) => !DESCRIBE.has(k))));
  return [...new Set([...body.matchAll(TENANT)].map((m) => m[1]))].sort();
}
const okSetting = (settings, k) => !!settings && Object.hasOwn(settings, k) && typeof settings[k] === 'string' && SETTING.test(settings[k]);
function fillTenant(chk, settings) {
  const fill = (v) => typeof v === 'string' ? v.replace(TENANT, (_, k) => settings[k])
    : Array.isArray(v) ? v.map(fill) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, fill(x)])) : v;
  return Object.fromEntries(Object.entries(chk).map(([k, v]) => [k, DESCRIBE.has(k) ? v : fill(v)]));
}

export async function runCheck(chk, call, asOf, settings = null) {
  const need = tenantKeys(chk);
  if (need.length) {
    const missing = need.filter((k) => !okSetting(settings, k));
    if (missing.length) return { id: chk.id, status: 'skipped', metric: null, population: null, failing: null, evidence: [], detail: 'needs tenant setting ' + missing.join(', ') };
    chk = fillTenant(chk, settings);
  }
  chk = Object.fromEntries(Object.entries(chk).map(([k, v]) => [k, ['population', 'failing'].includes(k) ? { ...v, args: render(keyOf(v, 'args'), asOf) } : v]));
  const res = { id: chk.id, status: 'error', metric: null, population: null, failing: null, evidence: [] };
  let pop, failing, bad;
  try {
    if (Object.hasOwn(chk, 'failing') && Object.hasOwn(chk, 'join')) throw pyErr('ValueError', 'join works on population rows (fail_when), not on a failing query');
    if (Object.hasOwn(chk, 'failing')) {
      const page = await call(keyOf(chk.failing, 'tool'), { ...keyOf(chk.failing, 'args'), limit: Object.hasOwn(chk, 'evidence_limit') ? chk.evidence_limit : 50 });
      failing = keyOf(page, 'total'); bad = keyOf(page, 'rows');
      pop = Object.hasOwn(chk, 'population') ? keyOf(await call(keyOf(chk.population, 'tool'), { ...keyOf(chk.population, 'args'), limit: 1 }), 'total') : null;
    } else {
      let all;
      [pop, all] = await rows(call, keyOf(chk, 'population'), Object.hasOwn(chk, 'max_rows') ? chk.max_rows : MAX_ROWS);
      if (typeof pop === 'number' && pop > all.length) throw populationTruncated(`population has ${pop} rows, fetched ${all.length}`);
      if (Object.hasOwn(chk, 'join')) bad = await join(all, chk, call, asOf);
      else {
        const rule = keyOf(chk, 'fail_when');
        bad = all.filter((r) => matches(r, rule, asOf));
      }
      failing = bad.length;
    }
  } catch (e) {
    if (e instanceof Unavailable) { res.status = 'skipped'; return res; }
    res.detail = e?.name && e.name !== 'Error' ? e.name : 'Exception'; // a failing tool is an error, never a red
    return res;
  }
  const metric = keyOf(chk, 'metric') === 'count' ? failing : (pyTruthy(pop) ? failing / pop : 0.0);
  Object.assign(res, { population: pop, failing, metric: pyRound(metric, 4) });
  res.status = metric <= keyOf(chk, 'green_max') ? 'green' : metric <= keyOf(chk, 'amber_max') ? 'amber' : 'red';
  const f = chk.evidence_field ?? null;
  if (pyTruthy(f)) {
    res.evidence = bad.filter((r) => pyTruthy(get(r, f)))
      .map((r) => createHash('sha256').update(pyStr(get(r, f)), 'utf8').digest('hex').slice(0, 16)).sort();
  }
  return res;
}

export async function runPack(pack, call, asOf, settings = null) {
  const results = [];
  for (const c of pack.checks) results.push(await runCheck(c, call, asOf, settings)); // sequential, like runner.py
  return { pack: pack.pack, as_of: asOf, results };
}

/** A `call` that answers from a fixture: {"responses": [{"tool", "match": "substring of json args", "total", "rows"}]}. */
export function fixtureCall(fixture) {
  return async (tool, args) => {
    const key = pyJsonSorted(args);
    for (const r of fixture.responses) {
      if (r.tool === tool && key.includes(r.match ?? '')) {
        if (r.unavailable) throw new Unavailable(tool);
        if (r.error) throw pyErr('RuntimeError', r.error);
        return { total: r.total, rows: r.rows ?? [], next_cursor: null };
      }
    }
    throw new Unavailable(`no fixture for ${tool} ${key}`);
  };
}

// json.dumps(obj, sort_keys=True): ", " and ": " separators, ASCII escapes
export function pyJsonSorted(v) {
  if (v === null || v === undefined) return 'null';
  if (v === true) return 'true';
  if (v === false) return 'false';
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : pyStr(v).replace(/^inf$/, 'Infinity').replace(/^-inf$/, '-Infinity').replace(/^nan$/, 'NaN');
  if (typeof v === 'string') return '"' + v.replace(/[\\"\u0000-\u001f\u007f-￿]/g, (c) => ({ '\\': '\\\\', '"': '\\"', '\n': '\\n', '\r': '\\r', '\t': '\\t', '\b': '\\b', '\f': '\\f' }[c] || '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'))) + '"';
  if (Array.isArray(v)) return '[' + v.map(pyJsonSorted).join(', ') + ']';
  return '{' + Object.keys(v).sort().map((k) => pyJsonSorted(k) + ': ' + pyJsonSorted(v[k])).join(', ') + '}';
}

if (typeof process !== 'undefined' && process.argv?.[1] && import.meta.url === `file://${process.argv[1]}`) { // CLI only: never runs when imported
  // usage: runner.mjs packs/x.json fixtures/x.json  -> results JSON (same as runner.py)
  const fs = await import('node:fs');
  const pack = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), fx = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
  process.stdout.write(JSON.stringify(await runPack(pack, fixtureCall(fx), fx.as_of ?? '2026-12-01', fx.tenant_settings ?? null), null, 1));
}
