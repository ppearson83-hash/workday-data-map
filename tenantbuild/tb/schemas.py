"""Workday schema slices, fetched at run time (TB-012). Stdlib only.

The repository keeps no copy of Workday's schemas (owner's rights decision, 2026-12-02). schemas.json lists, for each
operation Tenant Build checks requests against, where Workday publishes the service's WSDL, which root elements to
cut out of it, and the sha256 of that cut. load() fetches the WSDL from Workday's public API directory (https, no
redirects), checks the WSDL's hash before parsing it, cuts the slice with xsd.subset() and checks the slice's hash, then keeps the slice in a cache outside the repository (TB_SCHEMA_CACHE, by
default ~/.cache/tenantbuild-schemas). A slice whose hash differs is refused: Tenant Build then blocks the writes it
would have checked, rather than send a request it could not check.
"""
import hashlib, json, os, re, urllib.request
from .xsd import subset

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = "https://community.workday.com/sites/default/files/file-hosting/productionapi/"
MAX_BYTES = 30_000_000


class SchemaUnavailable(Exception):
    pass


def catalogue():
    return json.load(open(os.path.join(HERE, "schemas.json")))["operations"]


def cache_dir():
    d = os.environ.get("TB_SCHEMA_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "tenantbuild-schemas")
    r, root = os.path.realpath(d), os.path.realpath(os.path.dirname(HERE))
    if r == root or r.startswith(root + os.sep):
        raise SchemaUnavailable("the schema cache must sit outside the repository")
    return d


def url(entry):
    if not (re.fullmatch(r"[A-Za-z_]{1,64}", str(entry.get("service", ""))) and re.fullmatch(r"v\d{1,3}\.\d{1,2}", str(entry.get("version", "")))):
        raise SchemaUnavailable("schemas.json: service or version is not a plain name")
    return f"{HOST}{entry['service']}/{entry['version']}/{entry['service']}.wsdl"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SchemaUnavailable(f"the schema URL redirected (HTTP {code}); redirects are not followed")


def _open(u, timeout):
    return urllib.request.build_opener(_NoRedirect).open(u, timeout=timeout)


def _fetch(u, opener=None):
    if not u.startswith(HOST):
        raise SchemaUnavailable("schemas come only from Workday's public API directory")
    with (opener or _open)(u, timeout=180) as r:
        final = r.geturl() if hasattr(r, "geturl") else u
        if final != u:
            raise SchemaUnavailable("the schema came from another address than the one asked for")
        blob = r.read(MAX_BYTES + 1)
    if len(blob) > MAX_BYTES:
        raise SchemaUnavailable("the WSDL is larger than expected")
    return blob


_wsdl = {}


def load(operation, opener=None):
    """The checked XSD slice for one operation (text)."""
    entry = catalogue().get(operation)
    if entry is None:
        raise SchemaUnavailable(f"{operation} is not in tenantbuild/schemas.json")
    path = os.path.join(cache_dir(), f"{operation}.xsd")
    if os.path.exists(path):
        text = open(path, encoding="utf-8").read()
        if hashlib.sha256(text.encode()).hexdigest() == entry["sha256"]:
            return text
    u = url(entry)
    try:
        if u not in _wsdl:
            blob = _fetch(u, opener)
            got = hashlib.sha256(blob).hexdigest()
            if got != entry["wsdl_sha256"]:   # checked before the WSDL is parsed
                raise SchemaUnavailable(f"the {entry['service']} WSDL Workday publishes has changed (sha256 {got[:12]}); "
                                        "check it and update tenantbuild/schemas.json")
            _wsdl[u] = blob
        text = subset(_wsdl[u], entry["elements"])
    except SchemaUnavailable:
        raise
    except Exception as e:   # network, parse: the caller blocks the writes this would have checked
        raise SchemaUnavailable(f"could not get the {operation} schema: {type(e).__name__}: {e}"[:300])
    got = hashlib.sha256(text.encode()).hexdigest()
    if got != entry["sha256"]:
        raise SchemaUnavailable(f"the {operation} schema Workday publishes has changed (sha256 {got[:12]}); "
                                "check it and update tenantbuild/schemas.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return text
