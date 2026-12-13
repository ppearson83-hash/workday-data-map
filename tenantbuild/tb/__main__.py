"""python -m tb <request.json> <out_dir>   (run from tenantbuild/; see README.md)"""
import json, sys
from . import client as C


def main(argv):
    req_path, out = argv[1], argv[2]
    req = json.load(open(req_path))
    s = C.settings()
    if req.get("tenant") != C.tenant_fingerprint(s["tenant"]):
        print("refused: the request's tenant fingerprint does not match the configured tenant"); return 2
    cmd = req["command"]
    apply = bool(req.get("apply"))
    cl = C.Client(s, apply=apply)
    if cmd == "discover":
        from . import discover
        items = discover.run(cl, req, out)
        return 0 if all(i.get("status") == 200 for i in items) else 1
    if cmd == "dryrun":   # IND-016: plans an industry solution's files, never writes (the client has apply False)
        if apply:
            print("refused: a dry run never applies"); return 2
        from . import dryrun
        return dryrun.run(cl, req, out)
    if cmd in ("plan", "apply"):
        from . import runner
        if cmd == "apply" and not apply:
            print("refused: command apply needs \"apply\": true"); return 2
        return runner.run(cl, req, out, apply=(cmd == "apply"))
    print("unknown command", cmd); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
