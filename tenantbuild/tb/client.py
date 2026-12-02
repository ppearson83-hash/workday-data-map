"""Tenant Build's Workday client (TB-002). Stdlib only.

It can send exactly four kinds of request, and checks each one before it leaves:
  1. the OAuth refresh-token call;
  2. GET of a web service WSDL or XSD (public schema, no tenant records);
  3. a SOAP request whose root element is a Get_*_Request (reads);
  4. a SOAP write whose operation is on tenantbuild/ops.json, only when the client was made with apply=True.
Anything else raises Refused before a byte is sent. The settings are the migration pipeline's (MIGRATE_SETTINGS and
the WORKDAY_* secrets), so the same integration system user and its domain grants apply.
"""
import base64, datetime, hashlib, json, os, re, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

WD = "urn:com.workday/bsvc"
ENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"
VERSION = os.environ.get("WORKDAY_SOAP_VERSION", "v45.0")
HERE = os.path.dirname(os.path.abspath(__file__))
OPS_PATH = os.path.join(os.path.dirname(HERE), "ops.json")


class Refused(RuntimeError):
    """The client will not send this request."""


def write_ops():
    return {o["operation"]: o for o in json.load(open(OPS_PATH))["operations"]}


def settings(env=None):
    env = dict(os.environ if env is None else env)
    if env.get("MIGRATE_SETTINGS"):
        env = {**json.loads(env["MIGRATE_SETTINGS"]), **{k: v for k, v in env.items() if k != "MIGRATE_SETTINGS"}}
    tenant_url = env["WORKDAY_TENANT_URL"].rstrip("/")
    return {"host": env["WORKDAY_SERVICES_HOST"], "tenant": tenant_url.split("/")[-1],
            "client_id": env.get("WORKDAY_MIGRATE_CLIENT_ID") or env["WORKDAY_CLIENT_ID"],
            "secret": env["WORKDAY_MIGRATE_CLIENT_SECRET"], "refresh": env["WORKDAY_REFRESH_TOKEN"]}


def tenant_fingerprint(tenant):
    """What a request file names instead of the tenant: the first 12 hex of sha256(tenant name)."""
    return hashlib.sha256(tenant.encode()).hexdigest()[:12]


def envelope(body_xml):
    return ('<?xml version="1.0" encoding="UTF-8"?><env:Envelope xmlns:env="%s" xmlns:wd="%s"><env:Body>%s'
            '</env:Body></env:Envelope>' % (ENV_NS, WD, body_xml))


def _human_only():
    """SEC-002 human_only families, read from the live server's list so both guards use one pattern."""
    js = open(os.path.join(os.path.dirname(os.path.dirname(HERE)), "mcp", "write_allowlist.js")).read()
    m = re.search(r"export const HUMAN_ONLY = /(.+)/i;", js)
    if not m:
        raise Refused("human_only pattern not found in mcp/write_allowlist.js")
    return re.compile(m.group(1), re.I)


def request_elements():
    """Request elements not named <Operation>_Request, from ops.json: element -> operation name. Workday names a few
    that way (Add_Update_Organization sends Organization_Add_Update); only ones listed on ops.json are accepted, and
    each must be pinned to its operation: not a *_Request name, one of that operation's elements on schemas.json,
    listed once, never on a Get_ operation, and neither it nor the operation in a human_only family. Otherwise every
    request is refused, because a loose alias would route one request under another operation's tier."""
    pins = {op: set(e.get("elements", [])) for op, e in json.load(open(os.path.join(os.path.dirname(HERE), "schemas.json")))["operations"].items()}
    human = _human_only()
    out = {}
    for e in json.load(open(OPS_PATH))["operations"]:
        a, op = e.get("request_element"), e["operation"]
        if not a:
            continue
        name = op.split(".", 1)[1]
        why = ("ends in _Request" if a.endswith("_Request") else
               "is not a plain element name" if not re.fullmatch(r"[A-Z][A-Za-z_]{0,80}", a) else
               "is listed twice" if a in out else
               "is on a Get_ operation" if name.startswith("Get_") else
               "is in a human_only family" if human.search(a) or human.search(op) else
               "is not one of the operation's elements on schemas.json" if a not in pins.get(op, ()) else None)
        if why:
            raise Refused(f"ops.json request_element {a} for {op} {why}")
        out[a] = name
    return out


def root_operation(xml_text):
    """The SOAP body's root element name without _Request, e.g. Put_Location (or the operation an ops.json
    request_element stands for). Parsed, never pattern-matched."""
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    if root.tag != f"{{{ENV_NS}}}Envelope" or len(root) != 1 or root[0].tag != f"{{{ENV_NS}}}Body":
        raise Refused("SOAP envelope must hold exactly one Body and no Header")
    kids = list(root[0])
    aliases = request_elements()
    local = kids[0].tag[len(WD) + 2:] if len(kids) == 1 and kids[0].tag.startswith(f"{{{WD}}}") else ""
    if len(kids) != 1 or not local or not (local.endswith("_Request") or local in aliases):
        raise Refused("SOAP body must hold exactly one wd:*_Request element")
    alias_tags = {f"{{{WD}}}{a}" for a in aliases}
    for el in kids[0].iter():   # no second request or envelope smuggled inside the first
        if el is not kids[0] and (el.tag.endswith("_Request") or el.tag in alias_tags or el.tag.startswith(f"{{{ENV_NS}}}")):
            raise Refused("SOAP request must not contain another request or envelope element")
    return aliases[local] if local in aliases else local[:-len("_Request")]


def draft_auto_complete(xml_text):
    """The Auto_Complete value of the request's one Business_Process_Parameters, read from the parsed tree.
    Returns None unless the request holds exactly one Business_Process_Parameters (its direct child) with exactly one
    Auto_Complete, and no other Auto_Complete anywhere: comments, nesting and repeats can't change the answer."""
    req = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)[0][0]
    bpp = [el for el in req.iter(f"{{{WD}}}Business_Process_Parameters")]
    acs = [el for el in req.iter(f"{{{WD}}}Auto_Complete")]
    if len(bpp) != 1 or len(acs) != 1 or bpp[0] not in list(req) or acs[0] not in list(bpp[0]):
        return None
    return (acs[0].text or "").strip()


RULE_SWITCH = {"R-SETUP-002": ("AUTONOMY_OFF_R_SETUP_002", "AUTONOMY_OFF_R-SETUP-002")}


def demo_tenants(today=None):
    """Fingerprints of demo tenants whose entry has not expired (an entry is demo up to and including its expires day)."""
    today = today or datetime.date.today().isoformat()
    return {d["fingerprint"] for d in json.load(open(OPS_PATH)).get("demo_tenants", []) if today <= d["expires"]}


def rule_switched_off(rule, env=None):
    env = os.environ if env is None else env
    return any(str(env.get(k, "")).strip().lower() not in ("", "0", "false", "no", "off")
               for k in RULE_SWITCH.get(rule, ()))


def auto_complete_allowed(op, tenant_fp, env=None, today=None):
    """A draft_only operation may auto-complete only where ops.json says so (naming its rule), only on a listed demo
    tenant whose entry has not expired, and only while that rule's kill switch is off (R-SETUP-002)."""
    e = write_ops().get(op) or {}
    rule = e.get("rule")
    return (bool(e.get("demo_auto_complete")) and rule in RULE_SWITCH and not rule_switched_off(rule, env)
            and tenant_fp in demo_tenants(today))


def check_soap(service, xml_text, apply, tenant_fp=None):
    """Return 'read' or 'write', or raise Refused. Pure: tests call it directly."""
    if not re.fullmatch(r"[A-Za-z_]+", service):
        raise Refused("bad service name")
    op = root_operation(xml_text)
    if op.startswith("Get_"):
        return "read"
    entry = write_ops().get(f"{service}.{op}")
    if not entry:
        raise Refused(f"{service}.{op} is not on tenantbuild/ops.json")
    if entry.get("tier") == "draft_only":
        allowed = ("false", "true") if auto_complete_allowed(f"{service}.{op}", tenant_fp) else ("false",)
        if draft_auto_complete(xml_text) not in allowed:
            raise Refused(f"{service}.{op} is draft_only: it must send Business_Process_Parameters with Auto_Complete false"
                          " (true only on a demo tenant listed on ops.json, rule R-SETUP-002)")
    if not apply:
        raise Refused(f"{service}.{op} is a write and this run is a preview (apply is off)")
    return "write"


class Client:
    def __init__(self, s, apply=False, opener=None):
        self.s, self.apply, self.token, self.exp = s, apply, None, 0
        self.calls = {"token": 0, "schema": 0, "read": 0, "write": 0}
        self.open = opener or urllib.request.urlopen

    def auth(self):
        if self.token and self.exp > time.time() + 60:
            return self.token
        s = self.s
        req = urllib.request.Request(
            f"https://{s['host']}/ccx/oauth2/{s['tenant']}/token", method="POST",
            data=urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": s["refresh"]}).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": "Basic " +
                     base64.b64encode(f"{s['client_id']}:{s['secret']}".encode()).decode()})
        self.calls["token"] += 1
        j = json.load(self.open(req, timeout=60))
        self.token, self.exp = j["access_token"], time.time() + int(j.get("expires_in", 3600))
        return self.token

    def url(self, service):
        return f"https://{self.s['host']}/ccx/service/{self.s['tenant']}/{service}/{VERSION}"

    def schema(self, service, kind="wsdl"):
        if kind not in ("wsdl", "xsd") or not re.fullmatch(r"[A-Za-z_]+", service):
            raise Refused("schema fetch is wsdl or xsd of one service")
        self.calls["schema"] += 1
        req = urllib.request.Request(self.url(service) + "?" + kind, headers={"Authorization": "Bearer " + self.auth()})
        return self.open(req, timeout=300).read()

    def soap(self, service, body_xml):
        """Send one request; returns (http_status, response_bytes). A SOAP fault comes back as status 500, not raised."""
        xml_text = envelope(body_xml)
        kind = check_soap(service, xml_text, self.apply, tenant_fingerprint(self.s["tenant"]))
        tries = 1 if kind == "write" else 4   # a write is never retried: the next run re-reads and re-plans
        for attempt in range(tries):
            self.calls[kind] += 1
            req = urllib.request.Request(self.url(service), data=xml_text.encode(), method="POST",
                                         headers={"Authorization": "Bearer " + self.auth(),
                                                  "Content-Type": "text/xml; charset=utf-8"})
            try:
                r = self.open(req, timeout=300)
                return r.status, r.read()
            except urllib.error.HTTPError as e:
                body = e.read()
                if kind == "read" and e.code in (429, 502, 503, 504) and attempt < tries - 1:
                    time.sleep(2 ** attempt * 2); continue
                return e.code, body
        raise RuntimeError("unreachable")


def fault(xml_bytes):
    """The faultstring of a SOAP fault, or None."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return xml_bytes[:300].decode("utf-8", "replace")
    f = root.find(f".//{{{ENV_NS}}}Fault")
    if f is None:
        return None
    s = f.find("faultstring")
    return ((s.text if s is not None else None) or "fault").strip()
