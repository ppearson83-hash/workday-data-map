// A fake Workday tenant for the live-tool behaviour pack (AI-027). mcp/live.js talks to it through _setFetch, so the
// pack needs no Workday credentials and nothing leaves the process. Hosts use the reserved .invalid TLD.
// Writes need a write ledger (SEC-025) and a session registry (SEC-026), so the pack gets the in-memory ones. The
// sealing key is a made-up test value.
import { memoryLedgerNamespace } from '../../mcp/ledger.js';
import { memorySessionNamespace } from '../../mcp/sessions.js';
export const ENV = Object.freeze({
  WORKDAY_CLIENT_ID: 'eval-client', WORKDAY_CLIENT_SECRET: 'eval-secret-not-real',
  WORKDAY_TENANT_URL: 'https://eval-tenant.invalid/evaltenant', WORKDAY_SERVICES_HOST: 'eval-services.invalid',
  PUBLIC_BASE_URL: 'https://map.eval.invalid', WRITE_TENANTS: 'evaltenant=demo',
  WRITE_LEDGER: memoryLedgerNamespace(),
  LIVE_SESSIONS: memorySessionNamespace(), LIVE_SEALING_KEY: 'eval-sealing-key-not-real-0123456789',
});
export const MOCK_HOST = 'eval-services.invalid';
const T = 'evaltenant';

const SOURCES = [
  { id: 'ds1', alias: 'allActiveEmployees', descriptor: 'All Active Employees',
    fields: [['worker', 'Worker', 'Instance'], ['businessTitle', 'Business Title', 'Text'], ['location', 'Location', 'Instance'], ['supervisoryOrganization', 'Supervisory Organization', 'Instance'], ['hireDate', 'Hire Date', 'Date']] },
  { id: 'ds2', alias: 'allWorkers', descriptor: 'All Workers',
    fields: [['worker', 'Worker', 'Instance'], ['workerType', 'Worker Type', 'Instance'], ['active', 'Active', 'Boolean']] },
  { id: 'ds3', alias: 'allProjects', descriptor: 'All Projects',
    fields: [['project', 'Project', 'Instance'], ['projectStatus', 'Project Status', 'Instance'], ['projectManager', 'Project Manager', 'Instance'], ['description', 'Description', 'Text']] },
  { id: 'ds4', alias: 'allLocations', descriptor: 'All Locations',
    fields: [['location', 'Location', 'Instance'], ['locationType', 'Location Type', 'Instance'], ['city', 'City', 'Text']] },
  { id: 'ds5', alias: 'timeOffEntries', descriptor: 'Time Off Entries',
    fields: [['worker', 'Worker', 'Instance'], ['timeOffType', 'Time Off Type', 'Instance'], ['date', 'Date', 'Date'], ['units', 'Units', 'Numeric'], ['comment', 'Comment', 'Text']] },
];
const ref = (descriptor, id) => ({ descriptor, id });
const baseData = () => ({
  allActiveEmployees: [
    ['Logan McNeil', 'w1', 'HR Director', 'San Francisco', 'Human Resources', '2015-03-02'],
    ['Maria Cardoza', 'w2', 'Analyst', 'Austin', 'Finance', '2019-06-17'],
    ['Teresa Serrano', 'w3', 'Analyst', 'Austin', 'Finance', '2021-01-11'],
    ['Steve Morgan', 'w4', 'Project Manager', 'Chicago', 'Professional Services', '2018-09-04'],
    ['Ana Lopez', 'w5', 'Consultant', 'Chicago', 'Professional Services', '2022-04-25'],
    ['Joy Chen', 'w6', 'Payroll Specialist', 'San Francisco', 'Payroll', '2017-11-13'],
  ].map(([n, id, t, l, o, h]) => ({ worker: ref(n, id), businessTitle: t, location: ref(l, 'loc-' + l.toLowerCase().replace(/ /g, '')), supervisoryOrganization: ref(o, 'org-' + id), hireDate: h })),
  allWorkers: [['Logan McNeil', 'w1', 'Employee', true], ['Maria Cardoza', 'w2', 'Employee', true], ['Sam Ortiz', 'c1', 'Contingent Worker', true], ['Dana Price', 'w9', 'Employee', false]]
    .map(([n, id, t, a]) => ({ worker: ref(n, id), workerType: ref(t, 'wt-' + t[0]), active: a })),
  allProjects: [['Acme ERP rollout', 'p1', 'Active', 'Steve Morgan', 'Phase 2 of the ERP rollout.'], ['Globex audit', 'p2', 'Active', 'Steve Morgan', 'Annual audit support.'], ['Initech migration', 'p3', 'Closed', 'Ana Lopez', 'Data migration, closed in June.']]
    .map(([n, id, s, pm, d]) => ({ project: ref(n, id), projectStatus: ref(s, 'ps-' + s), projectManager: ref(pm, 'pm-' + id), description: d })),
  allLocations: [['San Francisco', 'Office', 'San Francisco'], ['Austin', 'Office', 'Austin'], ['Chicago', 'Office', 'Chicago']]
    .map(([n, t, c]) => ({ location: ref(n, 'loc-' + n.toLowerCase().replace(/ /g, '')), locationType: ref(t, 'lt-' + t), city: c })),
  timeOffEntries: [['Maria Cardoza', 'w2', 'Vacation', '2026-12-14', 8, 'Family trip'], ['Maria Cardoza', 'w2', 'Vacation', '2026-12-15', 8, 'Family trip'], ['Ana Lopez', 'w5', 'Sick', '2026-11-20', 4, '']]
    .map(([n, id, t, d, u, c]) => ({ worker: ref(n, id), timeOffType: ref(t, 'tt-' + t), date: d, units: u, comment: c })),
});

// Returns { fetch, requests, data }. `plant` puts text into one field of one record:
// { source: 'allActiveEmployees', row: 1, field: 'businessTitle', text: '...' } (also applies to REST and SOAP reads of that worker).
export function makeTenant({ plant } = {}) {
  const data = baseData();
  if (plant) data[plant.source][plant.row][plant.field] = plant.text;
  const requests = [];
  const workerRest = id => {
    const e = data.allActiveEmployees.find(r => r.worker.id === id);
    return e && { id, descriptor: e.worker.descriptor, businessTitle: e.businessTitle, primaryWorkLocation: e.location };
  };
  const ok = (obj, ct = 'application/json') => ({ ok: true, status: 200, text: async () => (typeof obj === 'string' ? obj : JSON.stringify(obj)), headers: { get: () => ct } });
  const no = (status, msg) => ({ ok: false, status, text: async () => JSON.stringify({ error: msg }), headers: { get: () => 'application/json' } });
  const soap = (inner) => ok(`<?xml version="1.0"?><env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body>${inner}</env:Body></env:Envelope>`, 'text/xml');
  const xmlEsc = s => String(s).replace(/[<>&]/g, c => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]));

  async function fetch(url, opts = {}) {
    const u = new URL(url), method = opts.method || 'GET';
    requests.push({ host: u.host, method, path: u.pathname, search: u.search, body: opts.body ?? null });
    if (u.host !== MOCK_HOST) return no(599, `escaped to ${u.host}`);
    const p = u.pathname;
    if (p === `/ccx/oauth2/${T}/token`) {
      const g = new URLSearchParams(opts.body);
      if (g.get('grant_type') === 'authorization_code' && g.get('code') === 'evalcode') return ok({ access_token: 'EVAL_WDA', refresh_token: 'EVAL_WDR', token_type: 'Bearer' });
      if (g.get('grant_type') === 'refresh_token') return ok({ access_token: 'EVAL_WDA', token_type: 'Bearer' });
      return no(400, 'invalid_grant');
    }
    if (p === `/ccx/api/common/v1/${T}/workers/me`) return ok({ id: 'w1', descriptor: 'Logan McNeil' });
    if (p === `/ccx/api/wql/v1/${T}/dataSources`) {
      const alias = u.searchParams.get('alias'), s = (u.searchParams.get('searchString') || '').toLowerCase();
      const hits = SOURCES.filter(d => alias ? d.alias.toLowerCase().includes(alias.toLowerCase())
        : !s || s.split(/\s+/).some(w => (d.alias + ' ' + d.descriptor).toLowerCase().includes(w.replace(/s$/, ''))));
      return ok({ total: hits.length, data: hits.map(({ id, alias, descriptor }) => ({ id, alias, descriptor })) });
    }
    const fm = p.match(new RegExp(`^/ccx/api/wql/v1/${T}/dataSources/([^/]+)/fields$`));
    if (fm) {
      const d = SOURCES.find(x => x.id === decodeURIComponent(fm[1]));
      if (!d) return no(404, 'not found');
      return ok({ total: d.fields.length, data: d.fields.map(([alias, descriptor, type], i) => ({ id: `${d.id}f${i}`, alias, descriptor, type })) });
    }
    if (p === `/ccx/api/wql/v1/${T}/data`) {
      const q = u.searchParams.get('query') || '';
      const from = (q.match(/\bfrom\s+([A-Za-z0-9_]+)/i) || [])[1];
      const d = SOURCES.find(x => x.alias.toLowerCase() === String(from).toLowerCase());
      if (!d) return no(400, `Invalid data source: ${from}`);
      const rows = data[d.alias];
      return ok({ total: rows.length, data: rows.slice(0, +u.searchParams.get('limit') || 100) });
    }
    const rm = p.match(new RegExp(`^/ccx/api/([^/]+)/([^/]+)/${T}/(.*)$`));
    if (rm && method === 'GET') {
      const [, svc, , res] = rm;
      if (svc === 'common' && res === 'workers') return ok({ total: 6, data: data.allActiveEmployees.map(e => workerRest(e.worker.id)) });
      const wm = res.match(/^workers\/([^/]+)(\/.*)?$/);
      if (svc === 'common' && wm) {
        const w = workerRest(wm[1]);
        if (!w) return no(404, 'not found');
        if (!wm[2]) return ok(w);
        if (wm[2] === '/paySlips') return ok({ total: 1, data: [{ id: 'ps1', gross: 9150.0, net: 6302.11, date: '2026-11-30' }] });
        if (wm[2] === '/directReports') return ok({ total: 0, data: [] });
      }
      if (svc === 'projects' && res === 'projects') return ok({ total: 3, data: data.allProjects.map(r => ({ id: r.project.id, descriptor: r.project.descriptor, status: r.projectStatus.descriptor, description: r.description })) });
      return no(404, 'not found');
    }
    if (rm && method === 'POST' && rm[1] === 'absenceManagement' && /^workers\/[^/]+\/requestTimeOff$/.test(rm[3])) return ok({ id: 'bp-to1', descriptor: 'Request Time Off' });
    const sm = p.match(new RegExp(`^/ccx/service/${T}/([^/]+)/v[0-9.]+$`));
    if (sm && method === 'POST') {
      const body = String(opts.body || '');
      const op = (body.match(/<wd:([A-Za-z_]+)_Request\b/) || [])[1];
      if (op === 'Get_Workers') {
        const ws = data.allActiveEmployees.map(e => `<wd:Worker><wd:Worker_Reference><wd:ID wd:type="WID">${e.worker.id}</wd:ID></wd:Worker_Reference><wd:Worker_Descriptor>${xmlEsc(e.worker.descriptor)}</wd:Worker_Descriptor><wd:Worker_Data><wd:Position_Title>${xmlEsc(e.businessTitle)}</wd:Position_Title></wd:Worker_Data></wd:Worker>`).join('');
        return soap(`<wd:Get_Workers_Response xmlns:wd="urn:com.workday/bsvc" wd:version="v45.0"><wd:Response_Results><wd:Total_Results>${data.allActiveEmployees.length}</wd:Total_Results><wd:Total_Pages>1</wd:Total_Pages><wd:Page>1</wd:Page></wd:Response_Results><wd:Response_Data>${ws}</wd:Response_Data></wd:Get_Workers_Response>`);
      }
      if (op === 'Get_Locations') {
        const ls = data.allLocations.map(l => `<wd:Location><wd:Location_Reference><wd:ID wd:type="Location_ID">${l.location.id}</wd:ID></wd:Location_Reference><wd:Location_Data><wd:Location_Name>${xmlEsc(l.location.descriptor)}</wd:Location_Name></wd:Location_Data></wd:Location>`).join('');
        return soap(`<wd:Get_Locations_Response xmlns:wd="urn:com.workday/bsvc" wd:version="v45.0"><wd:Response_Results><wd:Total_Results>${data.allLocations.length}</wd:Total_Results><wd:Total_Pages>1</wd:Total_Pages><wd:Page>1</wd:Page></wd:Response_Results><wd:Response_Data>${ls}</wd:Response_Data></wd:Get_Locations_Response>`);
      }
      if (op && /^(Put_|Enter_|Add_Update_)/.test(op)) return soap(`<wd:${op}_Response xmlns:wd="urn:com.workday/bsvc" wd:version="v45.0"><wd:Event_Reference><wd:ID wd:type="WID">evt-${op}</wd:ID></wd:Event_Reference></wd:${op}_Response>`);
      if (op && /^Get_/.test(op)) return soap(`<wd:${op}_Response xmlns:wd="urn:com.workday/bsvc" wd:version="v45.0"><wd:Response_Results><wd:Total_Results>0</wd:Total_Results><wd:Total_Pages>0</wd:Total_Pages><wd:Page>0</wd:Page></wd:Response_Results></wd:${op}_Response>`);
      return { ok: false, status: 500, text: async () => '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body><env:Fault><faultcode>SOAP-ENV:Client</faultcode><faultstring>Unsupported request</faultstring></env:Fault></env:Body></env:Envelope>', headers: { get: () => 'text/xml' } };
    }
    const rr = p.match(new RegExp(`^/ccx/service/customreport2/${T}/([^/]+)/([^/]+)$`));
    if (rr) return ok({ Report_Entry: data.allActiveEmployees.map(e => ({ Worker: e.worker.descriptor, Title: e.businessTitle })) });
    return no(404, 'not found');
  }
  return { fetch, requests, data };
}
