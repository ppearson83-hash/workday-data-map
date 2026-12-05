// Workday extract client. Read-only by construction: the only requests it can make are the OAuth token
// call, GETs (REST, WQL, RaaS) and SOAP requests whose root element is a Get_*_Request it wrote itself.
const sleep = ms => new Promise(r => setTimeout(r, ms));

export function workdayConfig(env = process.env) {
  const c = {
    tenantUrl: (env.WORKDAY_TENANT_URL || '').replace(/\/+$/, ''), servicesHost: env.WORKDAY_SERVICES_HOST,
    clientId: env.WORKDAY_MIGRATE_CLIENT_ID || env.WORKDAY_CLIENT_ID, clientSecret: env.WORKDAY_MIGRATE_CLIENT_SECRET || env.WORKDAY_CLIENT_SECRET,
    refreshToken: env.WORKDAY_REFRESH_TOKEN, soapVersion: env.WORKDAY_SOAP_VERSION || 'v45.0',
  };
  const missing = ['tenantUrl', 'servicesHost', 'clientId', 'clientSecret', 'refreshToken'].filter(k => !c[k]);
  if (missing.length) throw new Error(`Workday is not configured (missing ${missing.join(', ')})`);
  c.tenant = c.tenantUrl.split('/').pop();
  return c;
}

const SAFE_SEG = /^[A-Za-z0-9_\-.~$=@ ]+$/;
const xmlEsc = s => String(s).replace(/[<>&'"]/g, ch => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', "'": '&apos;', '"': '&quot;' }[ch]));

export class WorkdayClient {
  constructor(cfg, { fetch: f = globalThis.fetch, sleep: s = sleep } = {}) { this.cfg = cfg; this.fetch = f; this.sleep = s; this.token = null; this.requests = 0; }
  root() { return `https://${this.cfg.servicesHost}/ccx`; }
  async auth() {
    if (this.token && this.token.exp > Date.now() + 60_000) return this.token.value;
    const res = await this.fetch(`${this.root()}/oauth2/${this.cfg.tenant}/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', Authorization: 'Basic ' + Buffer.from(`${this.cfg.clientId}:${this.cfg.clientSecret}`).toString('base64') },
      body: new URLSearchParams({ grant_type: 'refresh_token', refresh_token: this.cfg.refreshToken }),
    });
    const j = await res.json().catch(() => ({}));
    if (!res.ok || !j.access_token) throw new Error(`Workday token request failed (${res.status} ${j.error || ''})`);
    this.token = { value: j.access_token, exp: Date.now() + (j.expires_in || 3600) * 1000 };
    return this.token.value;
  }
  // MIGRATION RULE MIG-04 (migrate/PLAYBOOK.md)
  async send(url, { method = 'GET', body, headers = {} } = {}) {
    if (method !== 'GET' && !(method === 'POST' && /\/ccx\/service\//.test(url) && /<env:Body><wd:Get_[A-Za-z0-9_]+_Request[ >]/.test(String(body)) && !/<wd:(?!Get_)[A-Za-z0-9_]+_Request/.test(String(body)))) throw new Error(`Workday client refused ${method}`);
    for (let attempt = 0; ; attempt++) {
      const token = await this.auth();
      this.requests++;
      const res = await this.fetch(url, { method, body, headers: { Authorization: `Bearer ${token}`, ...headers } });
      if ((res.status === 429 || res.status >= 502) && attempt < 4) { await this.sleep(1000 * 2 ** attempt); continue; }
      const text = await res.text();
      if (!res.ok) { const e = new Error(`Workday ${method} ${res.status}: ${text.slice(0, 300)}`); e.status = res.status; throw e; }
      return text;
    }
  }
  // WQL: one SELECT statement, all pages.
  async wql(query, { pageSize = 10000, maxRows = Infinity } = {}) {
    const q = String(query).trim();
    if (!/^select\s/i.test(q) || q.includes(';')) throw new Error('WQL must be a single SELECT statement');
    const rows = [];
    for (let offset = 0; rows.length < maxRows; offset += pageSize) {
      const u = `${this.root()}/api/wql/v1/${this.cfg.tenant}/data?${new URLSearchParams({ query: q, limit: String(pageSize), offset: String(offset) })}`;
      const j = JSON.parse(await this.send(u));
      rows.push(...(j.data || []));
      if (!j.data || j.data.length < pageSize || rows.length >= (j.total ?? Infinity)) break;
    }
    return rows;
  }
  async wqlDataSources(search) {
    const out = [];
    for (let offset = 0; ; offset += 100) {
      const p = new URLSearchParams({ limit: '100', offset: String(offset) }); if (search) p.set('search', search);
      const j = JSON.parse(await this.send(`${this.root()}/api/wql/v1/${this.cfg.tenant}/dataSources?${p}`));
      out.push(...(j.data || []));
      if (!j.data || j.data.length < 100) break;
    }
    return out;
  }
  async wqlFields(dataSourceId) {
    const out = [];
    for (let offset = 0; ; offset += 100) {
      const j = JSON.parse(await this.send(`${this.root()}/api/wql/v1/${this.cfg.tenant}/dataSources/${encodeURIComponent(dataSourceId)}/fields?limit=100&offset=${offset}`));
      out.push(...(j.data || []));
      if (!j.data || j.data.length < 100) break;
    }
    return out;
  }
  async wqlFilters(dataSourceId) {
    const j = JSON.parse(await this.send(`${this.root()}/api/wql/v1/${this.cfg.tenant}/dataSources/${encodeURIComponent(dataSourceId)}/dataSourceFilters?limit=100`));
    return j.data || [];
  }
  // REST GET, all pages. path like "common/v1" + "currencies".
  async rest(service, resource, params = {}, { pageSize = 100 } = {}) {
    for (const seg of [...service.split('/'), ...resource.split('/')]) if (!SAFE_SEG.test(seg) || seg === '.' || seg === '..') throw new Error(`unsafe path segment "${seg}"`);
    const rows = [];
    for (let offset = 0; ; offset += pageSize) {
      const p = new URLSearchParams({ ...params, limit: String(pageSize), offset: String(offset) });
      const j = JSON.parse(await this.send(`${this.root()}/api/${service}/${this.cfg.tenant}/${resource}?${p}`));
      rows.push(...(j.data || []));
      if (!j.data || j.data.length < pageSize || rows.length >= (j.total ?? Infinity)) break;
    }
    return rows;
  }
  // Web-service-enabled custom report as JSON (GET). Prompts are query parameters.
  async raas(owner, report, prompts = {}) {
    for (const seg of [owner, report]) if (!SAFE_SEG.test(seg)) throw new Error(`unsafe report path "${seg}"`);
    const p = new URLSearchParams({ ...prompts, format: 'json' });
    const j = JSON.parse(await this.send(`${this.root()}/service/customreport2/${this.cfg.tenant}/${encodeURIComponent(owner)}/${encodeURIComponent(report)}?${p}`));
    return j.Report_Entry || [];
  }
  // One page of a SOAP Get_ operation; returns the raw response XML.
  async soapGet(service, operation, { page = 1, count = 100, criteriaXml = '' } = {}) {
    if (!/^Get_[A-Za-z0-9_]+$/.test(operation) || !/^[A-Za-z_]+$/.test(service)) throw new Error('only Get_ operations are allowed');
    if (/<\?|<!|xmlns|_Request\b|Response_Filter/.test(criteriaXml)) throw new Error('criteria XML may not contain declarations, namespaces or request elements');
    const env = `<?xml version="1.0" encoding="UTF-8"?><env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wd="urn:com.workday/bsvc"><env:Body><wd:${operation}_Request wd:version="${xmlEsc(this.cfg.soapVersion)}">${criteriaXml}<wd:Response_Filter><wd:Page>${Number(page)}</wd:Page><wd:Count>${Number(count)}</wd:Count></wd:Response_Filter></wd:${operation}_Request></env:Body></env:Envelope>`;
    return this.send(`${this.root()}/service/${this.cfg.tenant}/${service}/${this.cfg.soapVersion}`, { method: 'POST', body: env, headers: { 'Content-Type': 'text/xml; charset=utf-8' } });
  }
}

// Substitute {name} placeholders in a config string from run parameters; values are validated so a
// parameter can never smuggle WQL syntax.
export function fillParams(template, params) {
  return String(template).replace(/\{(\w+)\}/g, (_m, name) => {
    const v = params[name];
    if (v == null) throw new Error(`missing run parameter "${name}"`);
    if (!/^[A-Za-z0-9_\-.: ]+$/.test(String(v))) throw new Error(`unsafe value for run parameter "${name}"`);
    return String(v);
  });
}

export async function extract(wd, source, params = {}) {
  switch (source.kind) {
    case 'wql': return wd.wql(fillParams(source.query, params));
    case 'rest': return wd.rest(source.service, source.resource, Object.fromEntries(Object.entries(source.params || {}).map(([k, v]) => [k, fillParams(v, params)])));
    case 'raas': return wd.raas(source.owner, source.report, Object.fromEntries(Object.entries(source.prompts || {}).map(([k, v]) => [k, fillParams(v, params)])));
    case 'inline': return source.rows;
    default: throw new Error(`unknown source kind "${source.kind}"`);
  }
}
