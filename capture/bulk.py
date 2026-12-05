#!/usr/bin/env python3
"""Bulk read-only capture of the demo tenant from GitHub Actions (TH-018). Stdlib only.

The live MCP pages at 48 KB, which is fine for the health packs but not for 150,000 journal lines, so bulk sources
are read here with the same refresh-token client the migration pipeline uses (repository secrets). Only two kinds of
request are possible: the OAuth token call and HTTP GET on /ccx/api/wql/v1 (WQL data, data sources, fields) and
/ccx/service/customreport2 (RaaS JSON). Output goes to a folder that the workflow uploads as a short-lived private
artifact; the owner's session copies it to the private project store. Nothing is committed.

usage: bulk.py <request.json> <out_dir>
{{tenant:report_owner}} in a report path is filled from the WORKDAY_REPORT_OWNER setting (TB-009).

CONN-002 step 2: a request that names "connection" and "pin" reads through the broker instead (BrokerClient): the job
runs in the tenant-read environment with no Workday secret, every read is one broker call, and the report owner is the
connection's report_owner setting on the Worker. Such a request never uses the settings or secrets above, and a request
without them never uses the broker: there is no fallback either way.
request: {"connection"?: "c_...", "pin"?: "tp_...", "items": [{"name", "catalog": true} | {"name", "describe": [aliases]} | {"name", "query"} | {"name", "source", "fields": "*", "where"?, "filter"?} |
                     {"name", "report": "owner/Report_Name", "params"?: {}}]}
"""
import base64, datetime, gzip, hashlib, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from tenant_access.broker import Broker, BrokerError, BrokerStop  # noqa: E402

PAGE = 10000


def settings():
    env = dict(os.environ)
    if env.get("MIGRATE_SETTINGS"):
        env = {**json.loads(env["MIGRATE_SETTINGS"]), **{k: v for k, v in env.items() if k != "MIGRATE_SETTINGS"}}
    tenant_url = env["WORKDAY_TENANT_URL"].rstrip("/")
    return {"host": env["WORKDAY_SERVICES_HOST"], "tenant": tenant_url.split("/")[-1],
            "client_id": env.get("WORKDAY_MIGRATE_CLIENT_ID") or env["WORKDAY_CLIENT_ID"],
            "secret": env["WORKDAY_MIGRATE_CLIENT_SECRET"], "refresh": env["WORKDAY_REFRESH_TOKEN"],
            # TB-009: the user who owns the Tenant Build check reports; a request says {{tenant:report_owner}}
            "report_owner": env.get("WORKDAY_REPORT_OWNER", "")}


def report_path(path, s):
    """A RaaS item's owner/Report_Name. {{tenant:report_owner}} is filled from the private setting, so a request in
    the public repository never names the owner; any other placeholder, or a missing setting, refuses the item."""
    if "{{tenant:report_owner}}" in path:
        if not s.get("report_owner"):
            raise RuntimeError("the request names {{tenant:report_owner}} but WORKDAY_REPORT_OWNER is not set")
        path = path.replace("{{tenant:report_owner}}", s["report_owner"])
    parts = path.split("/")
    if len(parts) != 2 or not all(re.fullmatch(r"[A-Za-z0-9_.@-]{1,120}", p) and p.strip(".") for p in parts):
        raise RuntimeError("a report item must be owner/Report_Name (letters, digits and _ . @ -), with no other placeholder")
    return path


class Client:
    def __init__(self, s):
        self.s, self.token, self.exp, self.calls = s, None, 0, 0

    def auth(self):
        if self.token and self.exp > time.time() + 60:
            return self.token
        s = self.s
        req = urllib.request.Request(f"https://{s['host']}/ccx/oauth2/{s['tenant']}/token", method="POST",
                                     data=urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": s["refresh"]}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " +
                                              base64.b64encode(f"{s['client_id']}:{s['secret']}".encode()).decode()})
        j = json.load(urllib.request.urlopen(req, timeout=60))
        self.token, self.exp = j["access_token"], time.time() + int(j.get("expires_in", 3600))
        return self.token

    def get(self, path, params):
        url = f"https://{self.s['host']}/ccx/{path}?" + urllib.parse.urlencode(params)
        for attempt in range(5):
            self.calls += 1
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.auth(), "Accept": "application/json"})
            try:
                return json.load(urllib.request.urlopen(req, timeout=300))
            except urllib.error.HTTPError as e:
                if e.code in (429, 502, 503, 504) and attempt < 4:
                    time.sleep(2 ** attempt * 2); continue
                raise RuntimeError(f"HTTP {e.code}: {e.read()[:400].decode('utf-8', 'replace')}")

    def wql(self, query, page=None):
        page = page or PAGE
        t = self.s["tenant"]
        rows, total, offset = [], None, 0
        while True:
            j = self.get(f"api/wql/v1/{t}/data", {"query": query, "limit": page, "offset": offset})
            data = j.get("data") or []
            total = j.get("total", total)
            rows += data
            offset += page
            if len(data) < page or (total is not None and len(rows) >= total):
                return total, rows

    def fields(self, alias):
        t = self.s["tenant"]
        ds = self.get(f"api/wql/v1/{t}/dataSources", {"alias": alias, "limit": 10}).get("data") or []
        ds = [d for d in ds if d.get("alias") == alias] or ds
        if not ds:
            raise RuntimeError(f"no data source {alias}")
        out, off = [], 0
        while True:
            j = self.get(f"api/wql/v1/{t}/dataSources/{ds[0]['id']}/fields", {"limit": 100, "offset": off})
            data = j.get("data") or []
            out += data
            off += 100
            if len(data) < 100:
                return out

    def report(self, path, params):
        owner, name = report_path(path, self.s).split("/", 1)
        j = self.get(f"service/customreport2/{self.s['tenant']}/{owner}/{name}", {**params, "format": "json"})
        rows = j.get("Report_Entry") or []
        return len(rows), rows


T = "T"  # BrokerClient paths carry this stand-in; the Worker builds every URL with the connection's own tenant
OWNER = "{{tenant:report_owner}}"


class BrokerClient(Client):
    """The same reads as Client, each sent to the read broker as one call (CONN-002 step 2). It holds no Workday
    secret and never sees the tenant name, its hosts or the report owner."""

    def __init__(self, broker):
        self.s, self.b, self.calls = {"tenant": T, "report_owner": ""}, broker, 0

    def auth(self):
        raise RuntimeError("a broker request never signs in to Workday")

    def get(self, path, params):
        self.calls += 1
        p = dict(params)
        ints = lambda *ks: {k: int(p.pop(k)) for k in ks if k in p}
        if path == f"api/wql/v1/{T}/data":
            tool, args = "wql_data", {"query": p.pop("query"), **ints("limit", "offset")}
        elif m := re.fullmatch(rf"api/wql/v1/{T}/dataSources(?:/([A-Za-z0-9_$~-]+)(?:/(fields|dataSourceFilters))?)?", path):
            tool, args = "wql_meta", {**({"id": m[1]} if m[1] else {}), **({"part": m[2]} if m[2] else {}), **ints("limit", "offset")}
            if "alias" in p:
                args["alias"] = p.pop("alias")
        else:
            raise RuntimeError("not a broker read")
        if p:
            raise RuntimeError("unexpected parameter for a broker read")
        try:
            return self.b.read_json(tool, args)
        except BrokerError as e:
            raise RuntimeError(str(e)) from None

    def wql(self, query, page=None):
        # The broker passes at most 5 MB per call: start at 2,000 rows and halve a page that is too large.
        page, rows, total, offset = page or 2000, [], None, 0
        while True:
            try:
                j = self.get(f"api/wql/v1/{T}/data", {"query": query, "limit": page, "offset": offset})
            except RuntimeError as e:
                if "too_large" in str(e) and page > 50:
                    page //= 2; continue
                raise
            data = j.get("data") or []
            total = j.get("total", total)
            rows += data
            offset += len(data)
            if len(data) < page or (total is not None and len(rows) >= total):
                return total, rows

    def report(self, path, params):
        owner, _, name = str(path).partition("/")
        if owner != OWNER or not re.fullmatch(r"[A-Za-z0-9_$~-]{1,120}", name):
            raise RuntimeError("a broker report item must be {{tenant:report_owner}}/Report_Name")
        self.calls += 1
        try:
            j = self.b.read_json("report_data", {"owner": OWNER, "report": name, **({"params": params} if params else {})})
        except BrokerError as e:
            raise RuntimeError(str(e)) from None
        rows = j.get("Report_Entry") or []
        return len(rows), rows


BROKER_URL = "https://workday-data-map.wdmap.workers.dev"


def client_for(req, env=None):
    """The one client a request may use: the broker when it names a connection, otherwise the legacy settings."""
    env = os.environ if env is None else env
    if "connection" in req or "pin" in req:
        if not re.fullmatch(r"c_[a-f0-9]{12}", str(req.get("connection", ""))) or not re.fullmatch(r"tp_[A-Za-z0-9_-]{22}", str(req.get("pin", ""))):
            raise SystemExit("a broker request needs both connection (c_...) and pin (tp_...)")
        return BrokerClient(Broker(env.get("BROKER_URL") or BROKER_URL, req["connection"], req["pin"], env=env))
    return Client(settings())


def run(req, out):
    c = client_for(req)
    os.makedirs(out, exist_ok=True)
    manifest = []
    # Stop starting new items before the job's timeout, so the upload step still runs (CAPTURE_BUDGET_MIN, default 100).
    deadline = time.time() + 60 * float(os.environ.get("CAPTURE_BUDGET_MIN", "100"))
    for it in req["items"]:
        started = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rec = {"name": it["name"], "captured_at": started}
        if time.time() > deadline:
            rec.update(status="skipped", error="time budget used up; put this item in a new request")
            manifest.append(rec); write_manifest(c, manifest, out)
            print(json.dumps({"name": it["name"], "status": "skipped"}), flush=True)
            continue
        try:
            if it.get("catalog"):
                rec["kind"] = "wql_data_sources"
                rows, off = [], 0
                while True:
                    data = c.get(f"api/wql/v1/{c.s['tenant']}/dataSources", {"limit": 100, "offset": off}).get("data") or []
                    rows += data; off += 100
                    if len(data) < 100:
                        break
                parts = [(None, len(rows), rows)]
            elif it.get("describe"):
                # Data source details (required parameters, prompts) and its filters, so a parameterised source can be queried.
                rec["kind"], rows = "wql_describe", []
                t = c.s["tenant"]
                for alias in it["describe"]:
                    row = {"alias": alias}
                    try:
                        ds = c.get(f"api/wql/v1/{t}/dataSources", {"alias": alias, "limit": 10}).get("data") or []
                        ds = [d for d in ds if d.get("alias") == alias] or ds
                        row["detail"] = c.get(f"api/wql/v1/{t}/dataSources/{ds[0]['id']}", {})
                        row["filters"] = c.get(f"api/wql/v1/{t}/dataSources/{ds[0]['id']}/dataSourceFilters", {"limit": 100}).get("data")
                    except BrokerStop:
                        raise
                    except Exception as e:  # noqa: BLE001 - record per alias
                        row["error"] = str(e)[:300]
                    rows.append(row)
                parts = [(None, len(rows), rows)]
            elif "report" in it:
                rec["kind"], rec["report"], rec["params"] = "raas", it["report"], it.get("params", {})
                total, rows = c.report(it["report"], it.get("params", {}))
                parts = [(None, total, rows)]
            elif "filters" in it:  # the data source's filters (some sources need one before they answer)
                rec["kind"], rec["source"] = "wql_filters", it["filters"]
                t = c.s["tenant"]
                ds = c.get(f"api/wql/v1/{t}/dataSources", {"alias": it["filters"], "limit": 10}).get("data") or []
                ds = [d for d in ds if d.get("alias") == it["filters"]] or ds
                if not ds:
                    raise RuntimeError(f"no data source {it['filters']}")
                rows = c.get(f"api/wql/v1/{t}/dataSources/{ds[0]['id']}/dataSourceFilters", {"limit": 100}).get("data") or []
                parts = [(None, len(rows), rows)]
            elif "query" in it:
                rec["kind"], rec["query"] = "wql", it["query"]
                total, rows = c.wql(it["query"], it.get("page"))
                parts = [(it["query"], total, rows)]
            else:
                fl = [f for f in c.fields(it["source"]) if f.get("alias")]
                rec["kind"], rec["source"], rec["field_count"] = "wql_all_fields", it["source"], len(fl)
                (open(os.path.join(out, it["name"] + ".fields.json"), "w")).write(json.dumps(fl, indent=1))
                skip = set(it.get("skip_fields", []))  # fields a previous run found unusable (need parameters, invalid)
                aliases = [f["alias"] for f in fl if f["alias"] != "workdayID" and f["alias"] not in skip]
                rec["skipped_fields"] = sorted(skip & {f["alias"] for f in fl})
                src = it["source"] + (f"({it['filter']})" if it.get("filter") else "")
                where = f" WHERE {it['where']}" if it.get("where") else ""
                parts = []
                for i in range(0, max(len(aliases), 1), it.get("chunk", 40)):
                    q = f"SELECT workdayID{''.join(', ' + a for a in aliases[i:i + it.get('chunk', 40)])} FROM {src}{where}"
                    try:
                        total, rows = c.wql(q, it.get("page"))
                        parts.append((q, total, rows))
                    except RuntimeError as e:  # one bad field must not lose the rest: retry field by field
                        for a in aliases[i:i + it.get("chunk", 40)]:
                            if len(rec.get("field_errors", {})) >= 300:  # the source itself is unusable; stop spending calls
                                rec.setdefault("field_errors", {})[a] = "not tried: too many field errors"; continue
                            q1 = f"SELECT workdayID, {a} FROM {src}{where}"
                            try:
                                total, rows = c.wql(q1, it.get("page")); parts.append((q1, total, rows))
                            except RuntimeError as e1:
                                rec.setdefault("field_errors", {})[a] = str(e1)[:200]
            rec["parts"] = []
            for n, (q, total, rows) in enumerate(parts):
                fn = f"{it['name']}.{n}.jsonl.gz"
                blob = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows).encode()
                with open(os.path.join(out, fn), "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
                    f.write(blob)
                rec["parts"].append({"file": fn, "query": q, "total": total, "row_count": len(rows),
                                     "query_hash": hashlib.sha256((q or json.dumps(it)).encode()).hexdigest()[:16],
                                     "sha256": hashlib.sha256(blob).hexdigest()})
            rec["status"] = "ok"
        except BrokerStop:  # the broker refused the job (401/403): stop at once, no retry, no fallback
            rec["status"], rec["error"] = "error", "stopped: the broker refused this job"
            manifest.append(rec); write_manifest(c, manifest, out)
            print(json.dumps({"name": rec["name"], "status": "stopped"}), flush=True)
            raise
        except Exception as e:  # noqa: BLE001 - record and continue with the next item
            rec["status"], rec["error"] = "error", str(e)[:500]
        manifest.append(rec)
        write_manifest(c, manifest, out)  # after every item, so a timed-out run still uploads what it has
        print(json.dumps({"name": rec["name"], "status": rec["status"]}), flush=True)  # public logs: no counts, no error text
    write_manifest(c, manifest, out)


def write_manifest(c, manifest, out):
    via = {"read_only": "broker read proxy (CONN-002)", "broker_bytes": c.b.bytes} if isinstance(c, BrokerClient) else {"read_only": "token + GET only"}
    json.dump({"calls": c.calls, **via, "items": manifest}, open(os.path.join(out, "manifest.json"), "w"), indent=1)


if __name__ == "__main__":
    try:
        run(json.load(open(sys.argv[1])), sys.argv[2])
    except BrokerStop as e:
        print(str(e), file=sys.stderr)  # a status and the broker's fixed code only
        sys.exit(3)
