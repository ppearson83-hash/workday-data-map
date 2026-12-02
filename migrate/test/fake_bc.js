// In-memory Business Central for tests: enough of API v2.0 to exercise upserts, journals and posting.
import { randomUUID } from 'node:crypto';
export function fakeBc({ failPostOnce = false } = {}) {
  const db = { companies: [{ id: 'co-1', name: 'TEST CO' }], customers: [], vendors: [], employees: [], journals: [], journalLines: [], dimensionSetLines: [], generalLedgerEntries: [], currencies: [], paymentTerms: [] };
  const log = [];
  let entryNo = 0, throttle = 0, failPost = failPostOnce, opThrottle = -1, keepGoing = false, dupOnInsert = false;
  const json = (status, body, headers = {}) => ({ ok: status < 400, status, headers: { get: k => headers[k.toLowerCase()] }, text: async () => (body == null ? '' : JSON.stringify(body)), json: async () => body });
  const matches = (row, filter) => {
    if (!filter) return true;
    return filter.split(' and ').every(c => {
      let m = /^(\w+) eq '(.*)'$/.exec(c); if (m) return String(row[m[1]]) === m[2].replace(/''/g, "'");
      m = /^(\w+) (ge|le) (\S+)$/.exec(c); if (m) return m[2] === 'ge' ? row[m[1]] >= m[3] : row[m[1]] <= m[3];
      throw new Error('fake BC: unsupported filter ' + c);
    });
  };
  async function fetch(url, { method = 'GET', body, headers = {} } = {}) {
    log.push({ method, url });
    if (url.includes('login.microsoftonline.com')) return json(200, { access_token: 'test-token', expires_in: 3600 });
    if (throttle > 0) { throttle--; return json(429, { error: { message: 'slow down' } }, { 'retry-after': '0' }); }
    const u = new URL(url); const path = decodeURIComponent(u.pathname).replace(/^.*\/api\/(microsoft\/automation\/)?v2\.0/, '');
    const payload = body ? JSON.parse(body) : undefined;
    if (path === '/$batch') {
      const responses = [];
      for (const [i, r] of payload.requests.entries()) {
        if (i === opThrottle) { opThrottle = -1; responses.push({ id: r.id, status: 429, body: { error: { message: 'slow down' } } }); if (keepGoing) continue; break; }
        const res = await fetch(url.replace('$batch', r.url), { method: r.method, body: r.body === undefined ? undefined : JSON.stringify(r.body), headers: r.headers });
        const text = await res.text(); responses.push({ id: r.id, status: res.status, body: text ? JSON.parse(text) : undefined });
        if (res.status >= 400) break;
      }
      return json(200, { responses });
    }
    if (path === '/companies') return json(200, { value: db.companies });
    let m = /^\/companies\(([^)]+)\)\/(.+)$/.exec(path); if (!m) return json(404, { error: { message: 'no route ' + path } });
    const rest = m[2];
    if ((m = /^journals\(([^)]+)\)\/Microsoft\.NAV\.post$/.exec(rest))) {
      if (failPost) { failPost = false; return json(500, { error: { message: 'posting failed' } }); }
      const lines = db.journalLines.filter(l => l.journalId === m[1]);
      if (Math.round(lines.reduce((s, l) => s + l.amount * 100, 0)) !== 0) return json(400, { error: { message: 'out of balance' } });
      for (const l of lines) db.generalLedgerEntries.push({ entryNumber: ++entryNo, postingDate: l.postingDate, documentNumber: l.documentNumber, accountNumber: l.accountNumber, debitAmount: l.amount > 0 ? l.amount : 0, creditAmount: l.amount < 0 ? -l.amount : 0 });
      db.journalLines = db.journalLines.filter(l => l.journalId !== m[1]);
      return json(204);
    }
    if ((m = /^journals\(([^)]+)\)\/journalLines$/.exec(rest))) {
      if (method === 'GET') return json(200, { value: db.journalLines.filter(l => l.journalId === m[1]) });
      const row = { id: randomUUID(), journalId: m[1], ...payload }; db.journalLines.push(row); if (dupOnInsert) { dupOnInsert = false; db.journalLines.push({ ...row, id: randomUUID() }); } return json(201, row);
    }
    if ((m = /^journalLines\(([^)]+)\)\/dimensionSetLines$/.exec(rest))) { const row = { ...payload, lineId: m[1] }; db.dimensionSetLines.push(row); return json(201, row); }
    if ((m = /^(\w+)\(([^)]+)\)$/.exec(rest))) {
      const table = db[m[1]]; const i = table.findIndex(r => r.id === m[2]); if (i < 0) return json(404, { error: { message: 'not found' } });
      if (method === 'DELETE') { table.splice(i, 1); return json(204); }
      if (method === 'PATCH') { if (!headers['If-Match']) return json(400, { error: { message: 'If-Match required' } }); Object.assign(table[i], payload); return json(200, table[i]); }
      return json(200, table[i]);
    }
    const table = db[rest]; if (!table) return json(404, { error: { message: 'no entity ' + rest } });
    if (method === 'GET') return json(200, { value: table.filter(r => matches(r, u.searchParams.get('$filter'))) });
    if (method === 'POST') { const row = { id: randomUUID(), '@odata.etag': 'W/"1"', ...payload }; table.push(row); return json(201, row); }
    return json(405, { error: { message: 'method' } });
  }
  return { fetch, db, log, throttleNext: n => { throttle = n; }, throttleOp: (i, { continueAfter = false } = {}) => { opThrottle = i; keepGoing = continueAfter; }, duplicateNextLine: () => { dupOnInsert = true; }, writes: () => log.filter(l => l.method !== 'GET' && !l.url.includes('login.microsoftonline.com')) };
}
export const bcCfg = { tenant: 't', clientId: 'c', clientSecret: 's', environment: 'TestSandbox', company: 'TEST CO', allowed: ['TestSandbox'], writeEnabled: true };
