"""Report library (TB-009): report packs a package calls in to prove it was built. Stdlib only.

Workday has no web service that creates a custom report, so each report is built by a person from a checklist and
then called through RaaS (Reports as a Service) by the read-only capture workflow. The pieces:

  reports/<pack>/<report>.json   one definition per report, in the engine's report_definition.yaml shape
                                 (report_name, report_type, enable_as_web_service, primary_business_object,
                                 data_source, prompts, columns of xml_alias, field, catalog, path, reference_field,
                                 calculated_field, domain), plus the pack, a title, the data source's WQL alias and
                                 `proves`: the package steps whose objects it reads back.
  packages/catalogue.json        report_packs: each pack lists its definition files; each package names its pack.

    python3 -m tb.cli reports <pack> <out_dir>                 checklist.md + capture-request.json (RaaS, GET only)
    python3 -m tb.cli verify-reports <pack> <capture_run_dir> <out.json>   row counts and missing columns per report

Field names and domains come from the reporting catalog (data/columns.parquet: `catalog` is table.column) and data
source names from Workday's delivered data source list; tests/test_reports.py checks both. The capture request names
the report owner as {{tenant:report_owner}}: capture/bulk.py fills it from the WORKDAY_REPORT_OWNER setting, so the
owner's user name never sits in the public repository. verify-reports writes counts and column names only, never a
row, and refuses an output path inside the repository.
"""
import gzip, json, os, re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.realpath(os.path.dirname(HERE))
REPORTS = os.path.join(HERE, "reports")
OWNER = "{{tenant:report_owner}}"
NAME = re.compile(r"TB_[A-Za-z0-9_]{1,80}")
ALIAS = re.compile(r"[a-z][a-z0-9_]{0,63}")
SHAPE = ("report_name", "title", "pack", "report_type", "enable_as_web_service", "primary_business_object",
         "data_source", "data_source_alias", "prompts", "columns", "proves")
COLUMN = ("xml_alias", "field", "catalog", "path", "reference_field", "calculated_field", "domain")


class ReportError(ValueError):
    pass


def catalogue():
    return json.load(open(os.path.join(HERE, "packages", "catalogue.json")))


def load(pack):
    """The pack's definitions, in the order the catalogue lists them, each checked for shape."""
    packs = catalogue()["report_packs"]
    if pack not in packs:
        raise ReportError(f"no report pack {pack!r}; packs: {', '.join(sorted(packs))}")
    out = []
    for rel in packs[pack].get("definitions", []):
        d = json.load(open(os.path.join(HERE, rel)))
        check_shape(d, rel, pack)
        out.append(d)
    if not out:
        raise ReportError(f"report pack {pack} has no definition files")
    return out


def check_shape(d, where, pack=None):
    missing = [k for k in SHAPE if k not in d]
    if missing:
        raise ReportError(f"{where}: missing {', '.join(missing)}")
    if not NAME.fullmatch(d["report_name"]):
        raise ReportError(f"{where}: report_name must look like TB_<Name> (letters, digits, underscores)")
    if pack and d["pack"] != pack:
        raise ReportError(f"{where}: pack {d['pack']} is listed under {pack}")
    if d["report_type"] != "Advanced" or d["enable_as_web_service"] is not True:
        raise ReportError(f"{where}: a check calls the report through RaaS, so it must be Advanced and a web service")
    if not d["columns"]:
        raise ReportError(f"{where}: no columns")
    seen = set()
    for c in d["columns"]:
        if tuple(k for k in COLUMN if k in c) != COLUMN:
            raise ReportError(f"{where}: column {c.get('xml_alias')} needs {', '.join(COLUMN)}")
        if not ALIAS.fullmatch(c["xml_alias"]) or c["xml_alias"] in seen:
            raise ReportError(f"{where}: xml_alias {c['xml_alias']!r} is not a unique lower-case name")
        seen.add(c["xml_alias"])


def checklist(pack):
    """The guided build: what a person types in Workday to create each report, then how to share it."""
    defs = load(pack)
    title = catalogue()["report_packs"][pack]["name"]
    lines = [f"# {title}: build checklist", "",
             "Workday has no web service that creates custom reports, so a person builds each one below. Sign in as the",
             "person who will own the reports (their user name is the WORKDAY_REPORT_OWNER setting the check uses).", ""]
    for n, d in enumerate(defs, 1):
        lines += [f"## {n}. {d['report_name']} ({d['title']})", "",
                  f"1. Run the task Create Custom Report. Report Name `{d['report_name']}`, Report Type Advanced,",
                  "   tick Enable As Web Service, and leave Optimized for Performance as Workday sets it.",
                  f"2. Data Source: `{d['data_source']}` (primary business object {d['primary_business_object']}).",
                  "3. On the Columns tab add these fields, in this order, from the business object shown:", "",
                  "| # | Business object | Field | Column heading override XML alias | Domain that secures it |",
                  "|---|---|---|---|---|"]
        lines += [f"| {i} | {c['path']} | {c['field']} | `{c['xml_alias']}` | {c['domain']} |"
                  for i, c in enumerate(d["columns"], 1)]
        lines += [""]
        k = 4
        if d["prompts"]:
            lines += [f"{k}. Prompts: keep the data source's prompt(s) ({', '.join(d['prompts'])}) optional, so the check can "
                      "run it without a value.", ""]
            k += 1
        lines += [f"{k}. Share it with the integration system user the capture workflow signs in as (Share tab: Share with",
                  "   specific authorized groups and users), and make sure that user's security groups hold Get or View on",
                  "   every domain in the table above.",
                  f"{k + 1}. Proves: {', '.join(d['proves'])}.", ""]
    lines += ["## Check", "", "Push the capture request this command wrote as `capture/requests/NNNN-<name>.json` on a branch.",
              "When the capture run finishes, fetch it with `capture/fetch_artifact.sh` into the private store and run",
              f"`python3 -m tb.cli verify-reports {pack} <capture_run_dir> <private store>/report-check.json`.", ""]
    return "\n".join(lines)


def item_name(d):
    return "tb_report_" + d["report_name"][3:].lower()


def capture_request(pack):
    """A capture request (capture/bulk.py): one RaaS GET per report, owner filled from the private setting."""
    return {"note": f"TB-009 report check for {pack}: one RaaS call per report, read only. The report owner is filled "
                    "from the WORKDAY_REPORT_OWNER setting.",
            "items": [{"name": item_name(d), "report": f"{OWNER}/{d['report_name']}", "params": {}} for d in load(pack)]}


def _rows(run_dir, rec):
    out = []
    for part in rec.get("parts", []):
        with gzip.open(os.path.join(run_dir, part["file"]), "rt", encoding="utf-8") as f:
            out += [json.loads(line) for line in f if line.strip()]
    return out


def verify(pack, run_dir):
    """Row count per report in a capture run, and any column no row carried (RaaS leaves blank values out, so that is
    for a person to look at, not a failure). No row value leaves here."""
    manifest = json.load(open(os.path.join(run_dir, "manifest.json")))
    by_name = {r["name"]: r for r in manifest.get("items", [])}
    out = {"pack": pack, "reports": [], "ok": True}
    for d in load(pack):
        rec = by_name.get(item_name(d))
        row = {"report_name": d["report_name"], "proves": d["proves"]}
        if rec is None:
            row.update(status="not_run")
        elif rec.get("status") != "ok":
            row.update(status="error", error=(rec.get("error") or "")[:300])
        else:
            rows = _rows(run_dir, rec)
            seen = set().union(*(r.keys() for r in rows)) if rows else set()
            # RaaS JSON leaves out a value that is blank, so a column absent from every row may just be empty: it is
            # listed for the person to look at, and only an empty report fails the check.
            row.update(status="ok" if rows else "empty", row_count=len(rows),
                       columns_not_seen=[c["xml_alias"] for c in d["columns"] if c["xml_alias"] not in seen] if rows else [])
        out["ok"] = out["ok"] and row["status"] == "ok"
        out["reports"].append(row)
    return out


def write_private(path, data):
    """Check results describe the tenant, so they go to the private store, never into the repository."""
    full = os.path.realpath(path)
    if full == REPO or full.startswith(REPO + os.sep):
        raise ReportError(f"{path} is inside the repository: write check results to the private store")
    os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
    json.dump(data, open(full, "w"), indent=1)
