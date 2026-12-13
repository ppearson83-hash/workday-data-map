"""MAP-033: the knowledge base snapshots describe columns in our own words, never in Workday's catalog text.

The research threads' masters copied the catalog's "Field Description" prose into five snapshot files. The right to
redistribute that text is not confirmed (security/rights/register.csv, S-CATALOG) and the repository is public, so
kb.refresh rewrites every description in those files from catalog facts only, with the same generator as the public
map (pipeline/summaries.py summarize(), MAP-032). The rewrite never reads the text it replaces.

    python3 -m kb.descriptions            # rewrite the committed snapshot in place, then update its manifests
    python3 -m kb.descriptions --check    # exit 1 if any listed file still differs from a rewrite

kb.refresh applies the same rewrite to every master file it copies (refresh.copied), so a refresh cannot bring
the catalog text back. tests/test_catalog_text.py scans every tracked file against the catalog hash list.
"""
import argparse
import csv
import io
import json
import sys
from pathlib import Path

from kb import gen_manifest, snapshot

sys.path.insert(0, str(snapshot.REPO / "pipeline"))
import summaries  # noqa: E402

csv.field_size_limit(sys.maxsize)

# Column-level CSVs: (kb, file) -> the header names of table, column, field, data type, key, references, domains.
COLUMNS = {
    ("finance", "data_model/columns.csv"): ("table_id", "column", "field_name"),
    ("psa", "data_model/columns.csv"): ("table_id", "column", "field_name"),
    ("hr", "data/hr_columns.csv"): ("table", "column", "field"),
}
# Table-level CSVs whose description ends in "e.g. <a column's catalog description>": the example is dropped.
TABLE_EXAMPLES = {("hr", "data/hr_tables.csv")}
# JSON entity profiles whose key_attributes carry column descriptions.
ENTITIES = {("hr", "data/hr_core_entities.json"): "data/hr_columns.csv"}
# Where each KB lists its tables' business object labels (the "objects" summaries.summarize() names).
TABLES = {"finance": ("data_model/tables.csv", "table_id"), "psa": ("data_model/tables.csv", "table_id"),
          "hr": ("data/hr_tables.csv", "table")}
NOTE = "{n} catalog descriptions rewritten in our own words (MAP-033)"


def files(kb=None):
    out = sorted({*COLUMNS, *TABLE_EXAMPLES, *ENTITIES})
    return [rel for k, rel in out if kb in (None, k)] if kb else out


def _split(v):
    return [x.strip() for x in str(v or "").split("|") if x.strip()]


def _read_csv(raw: bytes):
    text = raw.decode("utf-8")
    return text, list(csv.DictReader(io.StringIO(text, newline="")))


def _write_csv(text, rows, head):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=head, lineterminator="\r\n" if "\r\n" in text[:4096] else "\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def objects(kb, read):
    """table -> business object label, from the KB's own table list. read(rel) -> bytes."""
    rel, key = TABLES[kb]
    _, rows = _read_csv(read(rel))
    return {r[key]: r["business_object"] for r in rows if r.get(key) and r.get("business_object")}


def _column_text(row, names, objs):
    t, c, f = names
    return summaries.summarize(dict(table_name=row[t], column_name=row[c], field=row.get(f) or "",
                                    data_type=row.get("data_type") or "", key=row.get("key") or "",
                                    ref_tables=_split(row.get("reference_tables")),
                                    column_domains=_split(row.get("column_domains"))), objs)


def rewrite(kb, rel, raw: bytes, read):
    """(new bytes, notes) for one snapshot file. read(rel) gives the other files of the same KB as they will be
    copied (their business object labels and column facts are untouched by the rewrite)."""
    if (kb, rel) in COLUMNS:
        text, rows = _read_csv(raw)
        objs, names = objects(kb, read), COLUMNS[(kb, rel)]
        n = 0
        for r in rows:
            new = _column_text(r, names, objs)
            n += new != r["description"]
            r["description"] = new
        head = next(csv.reader(io.StringIO(text, newline="")))
        return _write_csv(text, rows, head), ([NOTE.format(n=n)] if n else [])
    if (kb, rel) in TABLE_EXAMPLES:
        text, rows = _read_csv(raw)
        n = 0
        for r in rows:
            d = r["description"]
            cut = d.find(" e.g. ")
            if cut >= 0:
                r["description"] = d[:cut].rstrip()
                n += 1
        head = next(csv.reader(io.StringIO(text, newline="")))
        return _write_csv(text, rows, head), ([NOTE.format(n=n)] if n else [])
    if (kb, rel) in ENTITIES:
        _, cols = _read_csv(read(ENTITIES[(kb, rel)]))
        objs, names = objects(kb, read), COLUMNS[(kb, ENTITIES[(kb, rel)])]
        by_key = {(r[names[0]], r[names[1]]): _column_text(r, names, objs) for r in cols}
        doc = json.loads(raw.decode("utf-8"))
        n = 0
        for e in doc.get("entities", []):
            for a in e.get("key_attributes", []):
                new = by_key.get((e["table"], a["column"])) or summaries.summarize(dict(
                    table_name=e["table"], column_name=a["column"], field=a.get("field") or "",
                    data_type=a.get("data_type") or "", key=a.get("key") or "",
                    ref_tables=_split(a.get("references")), column_domains=[]), objs)
                n += new != a.get("description")
                a["description"] = new
        out = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
        return out.encode("utf-8"), ([NOTE.format(n=n)] if n else [])
    return raw, []


def in_place(kb):
    """Rewrite one committed snapshot without its master. Returns {rel: notes} for the files that changed."""
    d = snapshot.kb_dir(kb)
    done = {}
    for rel in files(kb):
        # the entity file reads the column file's facts, which the rewrite leaves alone, so order does not matter
        new, notes = rewrite(kb, rel, (d / rel).read_bytes(), lambda r: (d / r).read_bytes())
        if new != (d / rel).read_bytes():
            (d / rel).write_bytes(new)
            done[rel] = notes
    return done


def update_hash_list(kb, done):
    """Record the rewrite in kb_manifest.json and SNAPSHOT.json. Master hashes stay as they were: the masters were
    not read."""
    d = snapshot.kb_dir(kb)
    man = gen_manifest.generate(snapshot.config_path(kb), d)
    snapshot.manifest_path(kb).write_text(json.dumps(man, indent=1, ensure_ascii=False) + "\n")
    hl = snapshot.hash_list()
    entry = hl[kb]
    for rel, notes in done.items():
        e = entry["files"][rel]
        e["sha256"] = snapshot.sha256(d / rel)
        red = [x for x in e.get("redacted", []) if "(MAP-033)" not in x] + notes
        if red:
            e["redacted"] = red
    entry["manifest_sha256"] = snapshot.sha256(d / "kb_manifest.json")
    entry["snapshot_sha256"] = snapshot.tree_sha(d)
    snapshot.HASH_LIST.write_text(json.dumps(hl, indent=1) + "\n")


def problems():
    out = []
    for kb, rel in files():
        d = snapshot.kb_dir(kb)
        new, _ = rewrite(kb, rel, (d / rel).read_bytes(), lambda r: (d / r).read_bytes())
        if new != (d / rel).read_bytes():
            out.append(f"{kb}/{rel}: descriptions are not the generated ones (run python3 -m kb.descriptions)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        bad = problems()
        for b in bad:
            print(b)
        return 1 if bad else 0
    for kb in snapshot.KBS:
        done = in_place(kb)
        if done:
            update_hash_list(kb, done)
        for rel, notes in done.items():
            print(f"{kb}/{rel}: {'; '.join(notes) or 'rewritten'}")
    print("now run pipeline/run.sh and python3 -m kb.validate --all --report-dir kb/reports, then commit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
