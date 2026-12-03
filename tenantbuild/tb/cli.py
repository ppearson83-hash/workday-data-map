"""Offline helpers, no tenant access (TB-003, TB-008):
  python3 -m tb.cli template <object>                      blank CSV and column guide
  python3 -m tb.cli check <object> <file.csv>              check a filled CSV against its template
  python3 -m tb.cli eib <object> <file.csv> <out.xlsx>     EIB spreadsheet for an eib step (a person loads it)
  python3 -m tb.cli guided <package> <out_dir> [step=file.csv ...]          checklist + read-back capture request
  python3 -m tb.cli verify-guided <package> <capture_run_dir> [step=file.csv ...]   compare the capture with the files
  python3 -m tb.cli seal-input <file.csv> inputs/<name>.csv.cms   seal a customer file to the input key (TB-011)
  python3 -m tb.cli menu <runs_dir> <out.html>             package menu with the last run per step (TB-011)
  python3 -m tb.cli reports <pack> <out_dir>               report pack build checklist + RaaS capture request (TB-009)
  python3 -m tb.cli verify-reports <pack> <capture_run_dir> <out.json>   row counts per report, written outside the repo
Data files for guided steps default to the step's demo file and must sit inside tenantbuild/."""
import json, os, sys
from . import template as T


def main(argv):
    if len(argv) >= 3 and argv[1] == "template":
        t = T.load(argv[2]); print(T.blank_csv(t)); print(T.guide_md(t)); return 0
    if len(argv) >= 4 and argv[1] == "check":
        t = T.load(argv[2]); rows, rejects = T.read(t, open(argv[3], encoding="utf-8-sig").read())
        print(json.dumps({"ok_rows": len(rows), "rejected": rejects}, indent=1)); return 1 if rejects else 0
    if len(argv) >= 5 and argv[1] == "eib":
        from . import eib
        t = T.load(argv[2]); rows, rejects = T.read(t, open(argv[3], encoding="utf-8-sig").read())
        if "eib" not in t:
            print(f"{argv[2]} has no eib block"); return 2
        eib.write_xlsx(t, rows, argv[4])
        print(json.dumps({"rows": len(rows), "rejected": rejects, "file": argv[4]}, indent=1)); return 1 if rejects else 0
    if len(argv) >= 4 and argv[1] in ("guided", "verify-guided"):
        from . import guided
        data = dict(a.split("=", 1) for a in argv[4:])
        if argv[1] == "guided":
            md, req, rejects = guided.build(argv[2], data)
            os.makedirs(argv[3], exist_ok=True)
            open(os.path.join(argv[3], "checklist.md"), "w").write(md)
            json.dump(req, open(os.path.join(argv[3], "capture-request.json"), "w"), indent=1)
            json.dump(rejects, open(os.path.join(argv[3], "rejects.json"), "w"), indent=1)
            print(json.dumps({"checklist": os.path.join(argv[3], "checklist.md"), "read_back_items": len(req["items"]),
                              "rejected": {k: len(v) for k, v in rejects.items()}}, indent=1))
            return 1 if rejects else 0
        rep = guided.verify(argv[2], guided.load_capture(argv[3]), data)
        print(json.dumps(rep, indent=1)); return 0 if rep["ok"] else 1
    if len(argv) >= 4 and argv[1] == "seal-input":
        from . import inputs
        print(json.dumps(inputs.seal(argv[2], argv[3]), indent=1)); return 0
    if len(argv) >= 4 and argv[1] == "menu":
        from . import menu
        menu.write(argv[2], argv[3]); print(argv[3]); return 0
    if len(argv) >= 4 and argv[1] == "reports":
        from . import reports as R
        os.makedirs(argv[3], exist_ok=True)
        open(os.path.join(argv[3], "checklist.md"), "w").write(R.checklist(argv[2]))
        req = R.capture_request(argv[2])
        json.dump(req, open(os.path.join(argv[3], "capture-request.json"), "w"), indent=1)
        print(json.dumps({"checklist": os.path.join(argv[3], "checklist.md"), "reports": len(req["items"])}, indent=1))
        return 0
    if len(argv) >= 5 and argv[1] == "verify-reports":
        from . import reports as R
        rep = R.verify(argv[2], argv[3])
        R.write_private(argv[4], rep)
        print(json.dumps({r["report_name"]: r["status"] for r in rep["reports"]}, indent=1))   # statuses only
        return 0 if rep["ok"] else 1
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
