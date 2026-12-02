// AI-025 scenario: three live writes against a mocked Workday, then the write records they left.
//   1. accepted: Enter_Time_Off, Workday returns an event WID
//   2. rejected by Workday: passes validate-only, then Workday answers 500 on the real submit
//   3. refused by this server: a submit without the preview's confirm_token
// mcp/test/live.test.js checks the records; blueprint/core/tests/test_write_ledger_event_log.py loads the event_log
// rows (`node mcp/test/ledger_scenario.mjs` prints them as JSON) into a core database built from the migrations.
// Everything here is invented: the tenant, the people and the IDs.
import { handleLive, _setFetch, _resetWrites, seal, config } from '../live.js';
import { memoryLedgerNamespace, toEventLog } from '../ledger.js';
import { memorySessionNamespace } from '../sessions.js';

const T = 'scenario_dev';
export function scenarioEnv(ledger = memoryLedgerNamespace()) {
  return { WRITE_LEDGER: ledger, LIVE_SESSIONS: memorySessionNamespace(), LIVE_SEALING_KEY: 'scenario-'.repeat(5), WORKDAY_CLIENT_ID: 'sc-client', WORKDAY_CLIENT_SECRET: 'sc-secret-not-real', WORKDAY_TENANT_URL: `https://impl.scenario.invalid/${T}`,
    WORKDAY_SERVICES_HOST: 'svc.scenario.invalid', PUBLIC_BASE_URL: 'https://map.scenario.invalid', WRITE_TENANTS: `${T}=demo`, AUDIT_PSEUDONYM_KEY: 'scenario-audit-key-not-real' };
}
const env = (xml) => ({ ok: true, status: 200, text: async () => `<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body>${xml}</env:Body></env:Envelope>`, headers: { get: () => 'text/xml' } });
function mock(url, opts = {}) {
  const u = new URL(url);
  if (u.pathname === `/ccx/api/common/v1/${T}/workers/me`) return { ok: true, status: 200, text: async () => JSON.stringify({ id: 'wid-scenario-1', descriptor: 'Sam Example' }), headers: { get: () => 'application/json' } };
  if (u.pathname === `/ccx/service/${T}/Absence_Management/v45.0`) {
    const validateOnly = /<wd:Validate_Only>true<\/wd:Validate_Only>/.test(opts.body);
    if (!validateOnly && opts.body.includes('2026-12-31')) return { ok: false, status: 500, text: async () => '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultcode>SOAP-ENV:Client.validationError</faultcode><faultstring>Validation error occurred. Balance too low</faultstring></env:Fault></env:Body></env:Envelope>' };
    return env('<wd:Enter_Time_Off_Response xmlns:wd="urn:com.workday/bsvc"><wd:Event_Reference><wd:ID wd:type="WID">evt0001scenario</wd:ID></wd:Event_Reference></wd:Enter_Time_Off_Response>');
  }
  return { ok: false, status: 404, text: async () => '{"error":"not found"}' };
}
const timeOff = (date) => ({ service: 'Absence_Management', operation: 'Enter_Time_Off',
  request_xml: `<wd:Enter_Time_Off_Data><wd:Worker_Reference><wd:ID wd:type="Employee_ID">90001</wd:ID></wd:Worker_Reference><wd:Date>${date}</wd:Date></wd:Enter_Time_Off_Data>` });

export async function runScenario() {
  const ENV = scenarioEnv();
  const cfg = config(ENV);
  _resetWrites();
  _setFetch(async (url, opts) => mock(url, opts));
  // A write session (SEC-026): registered in the session registry, scope read and write, ending in an hour.
  const sid = 'scenariosession0001', sx = Math.floor(Date.now() / 1000) + 3600;
  await ENV.LIVE_SESSIONS.get(ENV.LIVE_SESSIONS.idFromName('tenant:' + T)).open({ sid, actor: 'unknown', agent: 'Claude', scope: 'tenant.read tenant.write', expires_at: sx });
  const token = seal(cfg, 'access', { c: 'scenarioclient01', wa: 'WD-ACCESS-SCENARIO', we: Date.now() + 3600e3, ag: 'Claude', sid, sc: 'rw', sx, rg: 1 }, 3600);
  let id = 0;
  const call = async (name, args) => {
    const r = await handleLive({ method: 'POST', route: 'mcp', query: {}, ip: 't', headers: { 'content-type': 'application/json', authorization: `Bearer ${token}` },
      body: JSON.stringify({ jsonrpc: '2.0', id: ++id, method: 'tools/call', params: { name, arguments: args } }) }, ENV);
    const res = JSON.parse(r.body).result;
    return { isError: res.isError, data: res.isError ? res.content[0].text : JSON.parse(res.content[0].text) };
  };
  const results = {};
  const p1 = await call('tenant_soap_call', { ...timeOff('2026-12-24'), reason: 'book Christmas Eve off' });
  results.accepted = await call('tenant_soap_call', { ...timeOff('2026-12-24'), reason: 'book Christmas Eve off', mode: 'submit', confirm_token: p1.data.confirm_token, idempotency_key: 'scenario-0001' });
  const p2 = await call('tenant_soap_call', { ...timeOff('2026-12-31'), reason: 'book New Year\'s Eve off' });
  results.rejected = await call('tenant_soap_call', { ...timeOff('2026-12-31'), reason: 'book New Year\'s Eve off', mode: 'submit', confirm_token: p2.data.confirm_token, idempotency_key: 'scenario-0002' });
  results.refused = await call('tenant_soap_call', { ...timeOff('2027-01-02'), reason: 'book the 2nd of January off', mode: 'submit', idempotency_key: 'scenario-0003' });
  const receipts = (await call('tenant_write_records', { limit: 200 })).data;
  const eventLog = (await call('tenant_write_records', { limit: 200, format: 'event_log' })).data;
  const byRef = (await call('tenant_write_records', { event_ref: 'evt0001scenario' })).data;
  const ledger = ENV.WRITE_LEDGER._core('tenant:' + T);
  return { results, receipts, eventLog, byRef, records: ledger.find({ limit: 200 }).reverse(), verify: ledger.verify(), toEventLog };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  console.log = () => {}; // the runtime audit lines; stdout carries only the rows
  const s = await runScenario();
  process.stdout.write(JSON.stringify({ columns: s.eventLog.columns, rows: s.eventLog.rows }) + '\n');
}
