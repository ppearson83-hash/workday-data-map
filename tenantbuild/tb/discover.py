"""Read-only discovery for Tenant Build (TB-002): web service schemas, a few sample records and reference ID values.

A request item is one of
  {"name", "schema": "<Service>", "elements"?: [...]}                WSDL of one service, or the XSD subset for elements
  {"name", "service", "get": "Get_X", "count"?: 5, "criteria"?: ""}  first page of a Get_ operation
Output: <out>/<name>.xml.gz per item and <out>/manifest.json (status, bytes, fault text, sha256).
The output holds tenant records, so the workflow seals it before upload and it is never committed.
"""
import gzip, hashlib, json, os, re
from .client import Refused, fault


def get_body(op, count=5, page=1, criteria="", version="v45.0"):
    return (f'<wd:{op}_Request wd:version="{version}">{criteria}<wd:Response_Filter><wd:Page>{int(page)}</wd:Page>'
            f'<wd:Count>{int(count)}</wd:Count></wd:Response_Filter></wd:{op}_Request>')


def run(client, req, out):
    os.makedirs(out, exist_ok=True)
    items = []
    for it in req["items"]:
        rec = {"name": it["name"]}
        try:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(it["name"])):   # the name becomes a file name in out/
                raise Refused("bad item name")
            if "schema" in it:
                blob, status = client.schema(it["schema"], it.get("kind", "wsdl")), 200
                if it.get("operations_matching"):   # just the operation names (public schema)
                    from .xsd import operations
                    blob = json.dumps(operations(blob, it["operations_matching"])).encode()
                elif it.get("elements"):   # keep only the types these elements reach (public schema, small)
                    from .xsd import subset
                    blob = subset(blob, it["elements"]).encode()
            else:
                if not re.fullmatch(r"Get_[A-Za-z_]+", it["get"]):
                    raise Refused("discover only reads")
                status, blob = client.soap(it["service"], get_body(it["get"], it.get("count", 5), 1, it.get("criteria", "")))
            rec.update(status=status, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest())
            if status != 200:
                rec["fault"] = fault(blob)   # sealed in manifest.json only; the log gets the status
            with gzip.open(os.path.join(out, it["name"] + ".xml.gz"), "wb") as f:
                f.write(blob)
        except Exception as e:  # one item failing never stops the rest
            rec.update(status="error", error=f"{type(e).__name__}: {str(e)[:300]}")
        items.append(rec)
        print(json.dumps({"name": rec["name"], "status": rec["status"], "bytes": rec.get("bytes")}))
    json.dump({"command": "discover", "calls": client.calls, "items": items}, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    return items
