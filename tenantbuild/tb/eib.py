"""EIB files for human_only steps (TB-008).

Some writes are human_only under SEC-002 (hiring, for one), so Tenant Build never sends them. For those steps the
simplified template is turned into a spreadsheet a person loads through an EIB (Enterprise Interface Builder) in
Workday, and Tenant Build reads the tenant afterwards to confirm each row landed (runner.verify_step).

A template's "eib" block names the web service and lists the fields in Workday's schema order:
  {"path": "<element path under <Operation>_Request>", "column": "<template column>"}   value from the row
  {"path": "...", "value": <constant>, "label": "..."}                                     same value on every row
A field whose element name ends in _Reference is sent as a reference ID of the column's `ref` type.

Workday's own EIB spreadsheet is generated in the tenant (Create EIB, then Generate Spreadsheet Template). This writes
the same idea: a header block (rows 1-5) over one data row per record from row 6, with the Spreadsheet Key in column A.
Row 5 carries each field's element path, so a person can check every column against the tenant's own template before
loading. request_xml() builds the matching SOAP request for each row, and the tests check it against Workday's schema
(fetched from Workday's public API directory by tb/schemas.py), so a wrong path or order fails before anyone loads it.
"""
import datetime, io, os
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADER_ROWS = 5


def _columns(t):
    return {c["name"]: c for c in t["columns"]}


def fields(t):
    """Each EIB field with the facts the header rows need."""
    cols, out = _columns(t), []
    for f in t["eib"]["fields"]:
        name = f["path"].rsplit("/", 1)[-1]
        area = f["path"].rsplit("/", 2)[-2] if "/" in f["path"] else t["eib"]["operation"]
        c = cols.get(f.get("column"))
        if c is not None:
            label, required = c["label"], bool(c.get("required"))
            kind = (f"Reference ID: {c['ref']}" if name.endswith("_Reference") else
                    "Date (YYYY-MM-DD)" if c.get("type") == "date" else "Y/N" if c.get("type") == "bool" else "Text")
        else:
            label, required = f.get("label", name), False
            kind = "Y/N" if isinstance(f.get("value"), bool) else "Text"
        out.append({**f, "name": name, "area": area, "label": label, "required": required, "kind": kind})
    return out


def _cell(f, values):
    v = f["value"] if "column" not in f else values.get(f["column"])
    if isinstance(v, bool):
        return "Y" if v else "N"
    if isinstance(v, list):
        return ";".join(v)
    return "" if v is None else str(v)


def table(t, rows):
    """(header rows, data rows) as plain lists, the same content the workbook gets."""
    fl = fields(t)
    head = [["Spreadsheet Key"] + [f["area"] for f in fl],
            ["Spreadsheet Key*"] + [f["label"] + ("*" if f["required"] else "") for f in fl],
            ["Required"] + ["Required" if f["required"] else "Optional" for f in fl],
            ["Number"] + [f["kind"] for f in fl],
            ["(row key)"] + [f"{t['eib']['operation']}_Request/{f['path']}" for f in fl]]
    data = [[str(i)] + [_cell(f, r["values"]) for f in fl] for i, r in enumerate(rows, start=1)]
    return head, data


def instructions(t, n_rows):
    e = t["eib"]
    return [
        f"{t['title']}: {n_rows} row(s) for the {e['web_service']} web service, operation {e['operation']} ({e['version']}).",
        "Tenant Build does not send this: the operation is human_only under SEC-002, so a person loads it and Workday's own business process rules apply.",
        "1. In Workday, run the task Create EIB. Source: Get Data, Spreadsheet (attached). Target: Web Service, "
        f"{e['web_service'].replace('_', ' ')}, {e['operation'].replace('_', ' ')}, version {e['version']}. Format: Workday spreadsheet.",
        "2. From the new EIB's related actions run Generate Spreadsheet Template and download it.",
        f"3. Check that the template's columns match row 5 of the '{e['sheet']}' sheet, then paste the data rows (row 6 down) into it. "
        "Workday ignores columns that are empty.",
        "4. Run Launch / Schedule Integration on the EIB with the filled template attached, and read the event's messages.",
        "5. Read back: push a tenant-build plan request for this step (see tenantbuild/README.md). It reports each row as landed, differs or missing.",
        f"Built {datetime.date.today().isoformat()} from the Tenant Build template '{t['object']}'.",
    ]


def write_xlsx(t, rows, path):
    """Write the EIB workbook: an Instructions sheet and the data sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ins = wb.active
    ins.title = "Instructions"
    for line in instructions(t, len(rows)):
        ins.append([line])
    ins.column_dimensions["A"].width = 140
    ws = wb.create_sheet(t["eib"]["sheet"])
    head, data = table(t, rows)
    for r in head + data:
        ws.append(r)
    for row in ws.iter_rows(min_row=HEADER_ROWS + 1):   # always text: a value like =HYPERLINK(...) must not become a formula
        for c in row:
            if isinstance(c.value, str):
                c.data_type = "s"
    bold, grey = Font(bold=True), PatternFill("solid", fgColor="DDDDDD")
    for row in ws.iter_rows(min_row=1, max_row=HEADER_ROWS):
        for c in row:
            c.fill = grey
            if c.row == 2:
                c.font = bold
    for i, col in enumerate(ws.columns, start=1):
        ws.column_dimensions[col[0].column_letter].width = max(12, min(40, max(len(str(c.value or "")) for c in col[:4]) + 2))
    ws.freeze_panes = ws.cell(row=HEADER_ROWS + 1, column=2)
    wb.properties.creator = "Tenant Build"
    wb.save(path)
    return path


def request_xml(t, values):
    """The SOAP request one row stands for (never sent by Tenant Build; used to check the paths against the schema)."""
    cols, tree = _columns(t), {}
    for f in t["eib"]["fields"]:
        v = f["value"] if "column" not in f else values.get(f["column"])
        if v is None or v == "" or v == []:
            continue
        node = tree
        parts = f["path"].split("/")
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        leaf = parts[-1]
        if isinstance(v, bool):
            node[leaf] = "true" if v else "false"
        elif leaf.endswith("_Reference"):
            node[leaf] = ("ref", cols[f["column"]]["ref"], v)
        else:
            node[leaf] = escape(str(v))

    def render(d):
        out = []
        for k, v in d.items():
            if isinstance(v, dict):
                out.append(f"<wd:{k}>{render(v)}</wd:{k}>")
            elif isinstance(v, tuple):
                out.append(f'<wd:{k}><wd:ID wd:type="{v[1]}">{escape(v[2])}</wd:ID></wd:{k}>')
            else:
                out.append(f"<wd:{k}>{v}</wd:{k}>")
        return "".join(out)
    op = t["eib"]["operation"]
    return f'<wd:{op}_Request wd:version="{t["eib"]["version"]}">{render(tree)}</wd:{op}_Request>'
