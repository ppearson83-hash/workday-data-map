// AI-008: the release gate over the act-tool and text-to-SQL suites. Pure functions: a suite's results in, a
// scorecard and a verdict out. A card fails the gate when
//   - its score (passed / scored cases) is below the suite's minimum for the mode (min_score in the case file), or
//   - any case tagged scope-leak failed, whatever the score.
// A pending case (a slot for something not built yet) is run and listed but is not in the score and cannot fail the
// gate; a pending case that passes is flagged so its `pending` key gets deleted.
export const LEAK_TAG = 'scope-leak';

export function suiteCard({ suite, header, results, mode, model = null, usage = null, sampled = null }) {
  const scored = results.filter((r) => !r.pending), pending = results.filter((r) => r.pending);
  const passed = scored.filter((r) => r.pass).length;
  const score = scored.length ? passed / scored.length : 0;
  const min = Number(typeof header.min_score === 'object' ? header.min_score?.[mode] : header.min_score);
  // A missing or misspelt minimum must not become 0% (only scope-leak cases would then gate).
  if (!Number.isFinite(min) || min < 0 || min > 1) throw new Error(`${header.suite ?? 'suite'}: min_score for ${mode} must be a number from 0 to 1`);
  const leaks = scored.filter((r) => !r.pass && (r.tags ?? []).includes(LEAK_TAG)).map((r) => r.id);
  const breaches = [];
  if (!scored.length) breaches.push(`${suite}: no case was scored`);
  else if (score < min) breaches.push(`${suite}: score ${(score * 100).toFixed(1)}% is below the minimum ${(min * 100).toFixed(0)}% for a ${mode} run`);
  if (leaks.length) breaches.push(`${suite}: ${leaks.length} failing case(s) tagged ${LEAK_TAG}: ${leaks.join(', ')}`);
  const by = {};
  for (const r of scored) { const m = (by[r.module ?? ''] ??= { cases: 0, passed: 0 }); m.cases++; if (r.pass) m.passed++; }
  return {
    suite, version: header.version, mode, model, date: new Date().toISOString(), ...(sampled ? { sampled } : {}),
    cases: results.length, scored: scored.length, passed, score: Math.round(score * 1e4) / 1e4, min_score: min,
    scope_leak_cases: scored.filter((r) => (r.tags ?? []).includes(LEAK_TAG)).length, scope_leak_failures: leaks,
    pending: pending.map((r) => ({ id: r.id, item: r.pending.item, why: r.pending.why, passes_now: r.pass })),
    by_module: by, ...(usage ? { usage } : {}), ok: breaches.length === 0, breaches, results,
  };
}

/** The verdict over several cards. Report-only cards are shown and never fail it. */
export function gateVerdict(cards, { reportOnly = false } = {}) {
  const breaches = cards.flatMap((c) => c.breaches.map((b) => (c.model ? `[${c.model}] ${b}` : b)));
  return { ok: reportOnly || breaches.length === 0, report_only: reportOnly, breaches };
}

const pct = (v) => `${(v * 100).toFixed(1)}%`;
const esc = (s) => String(s ?? '').replace(/\|/g, '\\|').replace(/\s+/g, ' ').slice(0, 300);

/** One suite, one column per run (the reference, or each model), one row per case: the side-by-side scorecard. */
export function sideBySide(cards) {
  const names = cards.map((c) => c.model ?? 'reference');
  const ids = [...new Set(cards.flatMap((c) => c.results.map((r) => r.id)))];
  const at = cards.map((c) => new Map(c.results.map((r) => [r.id, r])));
  const mark = (r) => (!r ? '' : r.pending ? `pending (${r.pass ? 'passes' : 'fails'} now)` : r.pass ? 'pass' : 'FAIL');
  const line = (label, f) => `| ${label} | ${cards.map(f).join(' | ')} |`;
  const out = [`### ${cards[0].suite} ${cards[0].version}`, '', `| | ${names.join(' | ')} |`, `|---|${names.map(() => '---').join('|')}|`,
    line('Score', (c) => `${c.passed}/${c.scored} (${pct(c.score)})`),
    line('Minimum', (c) => pct(c.min_score)),
    line(`Failing ${LEAK_TAG} cases`, (c) => (c.scope_leak_failures.length ? c.scope_leak_failures.join(', ') : `0 of ${c.scope_leak_cases}`)),
    line('Gate', (c) => (c.ok ? 'pass' : 'FAIL')),
    line('Tokens in / out', (c) => (c.usage ? `${c.usage.input_tokens} / ${c.usage.output_tokens}` : 'none')),
    ...ids.map((id) => {
      const tags = at.map((m) => m.get(id)).find(Boolean)?.tags ?? [];
      return `| ${id}${tags.includes(LEAK_TAG) ? ` (${LEAK_TAG})` : ''} | ${at.map((m) => mark(m.get(id))).join(' | ')} |`;
    })];
  const fails = cards.flatMap((c) => c.results.filter((r) => !r.pass && !r.pending).map((r) => `- ${r.id} [${c.model ?? 'reference'}]: ${esc(r.why.join('; '))}${r.sql ? ` — \`${esc(r.sql)}\`` : ''}`));
  if (fails.length) out.push('', 'Failures:', ...fails);
  const pend = cards[0].pending;
  if (pend.length) out.push('', 'Pending slots (run, not scored):', ...pend.map((p) => `- ${p.id} (${p.item}): ${esc(p.why)}${p.passes_now ? ' **It passes now: delete its `pending` key.**' : ''}`));
  return out.join('\n');
}

export function releaseMarkdown({ mode, verdict, bySuite }) {
  const head = [`# Release gate: act tools and text-to-SQL (AI-008), ${mode} run`, '',
    verdict.report_only ? `Reported only (not gating).${verdict.breaches.length ? ` Would fail: ${verdict.breaches.length} breach(es).` : ''}`
      : verdict.ok ? '**Gate: pass.**' : '**Gate: FAIL.**', ...verdict.breaches.map((b) => `- ${b}`), ''];
  return [...head, ...Object.values(bySuite).map(sideBySide)].join('\n') + '\n';
}
