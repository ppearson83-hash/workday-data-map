"""MAP-032: our own column descriptions for the public map, written from catalog facts only.

The catalog export's "Field Description" text is Workday's prose, and we have not confirmed the right to
redistribute it (security/rights/register.csv). The public map keeps the facts (table, column and field names,
data types, keys, the tables a key points at, security domains) and describes each column in our own words,
built only from those facts. This script never reads the description text it replaces.

    python3 pipeline/summaries.py apply data
        Rewrite data/columns.parquet's description column with the generated summaries. Idempotent; run.sh runs
        it after the first stage, so the committed file always matches this generator (CI fails on drift).
    python3 pipeline/summaries.py originals <workday_core_catalog.xlsx> <out.json>
        Private: write Workday's own text, keyed "table.column", for the local viewer (npm run local shows it when
        the file sits in PIPELINE_SOURCE_DIR). Never write it inside the repository.
    python3 pipeline/summaries.py hashes <workday_core_catalog.xlsx> [pipeline/catalog_text_hashes.txt]
        Write the SHA-256 of every catalog description and sentence (normalised), so CI can prove no published
        file carries the text without holding the text itself (tests/test_catalog_text.py).
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HASHES = ROOT / "pipeline" / "catalog_text_hashes.txt"
GENERIC_DOMAINS = {"Public Reporting Items", "Audits: Workday Support", "Internal Requests (public)"}
FRAGMENT_BREAKS = r"[.!?](?=\s|$|[\"'`])|[:;\"`|<>{}\[\]\n\t]"
MIN_WORDS = 5   # shorter catalog phrases ("The name.") are not distinctive enough to count as copied text


# ---------- summaries (facts in, our words out) ----------

def humanize(table_name: str) -> str:
    words = [w for w in str(table_name).split("_") if w]
    return " ".join(w if w.isdigit() else w.capitalize() for w in words) or str(table_name)


def _type_phrase(data_type: str, field: str) -> str:
    dt = (data_type or "").upper()
    f = (field or "").lower()
    if dt == "BOOLEAN":
        return "a yes/no flag"
    if dt == "DATE":
        return "a date"
    if dt == "TIMESTAMP":
        return "a date and time"
    if dt.startswith("DECIMAL"):
        if re.search(r"amount|cost|price|balance|total|value|salary|rate amount|fee", f):
            return "a decimal amount"
        if re.search(r"percent|ratio|rate|factor", f):
            return "a decimal rate or percentage"
        if re.search(r"count|number|quantity|units|hours|days", f):
            return "a decimal quantity"
        return "a decimal number"
    if dt in ("BIGINT", "INTEGER", "INT"):
        return "a whole number"
    if dt == "VARCHAR":
        return "text"
    if dt.startswith("ARRAY"):
        return "a list of internal keys"
    return f"a {dt.lower()} value" if dt else "a value"


def _refs_phrase(refs, objects, many: bool) -> str:
    names = [objects.get(r) or humanize(r) for r in refs]
    if not names:
        return "points at other records" if many else "points at another record"
    if len(names) == 1:
        return f"points at {'one or more' if many else 'one'} {names[0]} record{'s' if many else ''}"
    shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"points at {'records' if many else 'a record'} of one of {len(names)} kinds ({shown})"


def summarize(row: dict, objects: dict) -> str:
    """One column, described from its facts. row: table_name, column_name, field, data_type, key, ref_tables,
    column_domains. objects: table_name -> business object label."""
    table, col = row["table_name"], row["column_name"]
    obj = objects.get(table) or humanize(table)
    field = (row.get("field") or humanize(col)).strip()
    key = row.get("key") or ""
    refs = [r for r in (row.get("ref_tables") or []) if r]
    if key == "PK":
        text = f"Primary key: the internal number that identifies each {obj} row. Other tables join to it."
    elif col == "workday_id":
        text = f"The Workday ID (WID) of the {obj}, as text. Use it to match rows across reports and APIs."
    elif col == "display_id":
        text = f"The label Workday shows on screen for this {obj}."
    elif key in ("FK", "FK[]"):
        many = key == "FK[]"
        text = f"{field} on the {obj}. Foreign key: {_refs_phrase(refs, objects, many)}."
    else:
        text = f"{field} on the {obj}, held as {_type_phrase(row.get('data_type'), field)}."
    doms = [d for d in (row.get("column_domains") or []) if d and d not in GENERIC_DOMAINS]
    if len(doms) == 1:
        text += f" Secured by the {doms[0]} domain."
    elif doms:
        text += f" Secured by {len(doms)} domains, including {doms[0]}."
    return text


def apply(data_dir: Path) -> int:
    import pandas as pd
    cols = pd.read_parquet(data_dir / "columns.parquet")
    tabs = pd.read_parquet(data_dir / "tables.parquet", columns=["table_name", "business_object"])
    objects = {t: str(b) for t, b in zip(tabs.table_name, tabs.business_object) if b is not None and str(b) != "nan"}
    def lst(v):
        return [] if v is None else [str(x) for x in v]
    cols["description"] = [
        summarize(dict(table_name=r.table_name, column_name=r.column_name, field=r.field, data_type=r.data_type,
                       key=r.key if isinstance(r.key, str) else "", ref_tables=lst(r.ref_tables),
                       column_domains=lst(r.column_domains)), objects)
        for r in cols.itertuples(index=False)]
    cols.to_parquet(data_dir / "columns.parquet", index=False, compression="zstd")
    print(f"columns.parquet: {len(cols)} descriptions written from catalog facts (MAP-032)")
    return 0


# ---------- the private originals and their hashes ----------

def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(text).lower())).strip()


def sentences(text: str):
    """The whole text plus each sentence, normalised, keeping only those of MIN_WORDS words or more."""
    raw = str(text)
    # Fragments end at sentence marks, labels, quotes and separators, so a sentence is found whether it is a whole
    # value, follows "Label: ", sits inside a JSON or JS string literal, or runs straight into the next sentence.
    parts = [raw] + re.split(FRAGMENT_BREAKS, raw)
    seen = set()
    for p in parts:
        n = normalise(p)
        if len(n.split()) >= MIN_WORDS and n not in seen:
            seen.add(n)
            yield n


def digest(normalised: str) -> str:
    return hashlib.sha256(normalised.encode()).hexdigest()


def read_originals(xlsx: Path) -> dict:
    import pandas as pd
    df = pd.read_excel(xlsx, header=2, usecols=["Table", "Column", "Field Description"])
    return {f"{t}.{c}": str(d) for t, c, d in zip(df["Table"], df["Column"], df["Field Description"])
            if isinstance(d, str) and d.strip()}


def _outside_repo(p: Path) -> None:
    if ROOT in p.resolve().parents:
        sys.exit(f"{p} is inside the repository; Workday's text stays in the private store (MAP-032, SEC-035)")


def originals(xlsx: Path, out: Path) -> int:
    _outside_repo(out)
    text = read_originals(xlsx)
    out.write_text(json.dumps(text, ensure_ascii=False, sort_keys=True))
    print(f"{out}: {len(text)} catalog descriptions (private, local viewer only)")
    return 0


def catalog_names(xlsx: Path) -> set:
    """Normalised names (tables, columns, field labels, business objects): facts that stay public even where a
    description just repeats one."""
    import pandas as pd
    df = pd.read_excel(xlsx, header=2, usecols=["Table", "Column", "Field for Column", "Business Object for Table"])
    out = set()
    for c in df.columns:
        for v in df[c].dropna().astype(str):
            out.add(normalise(v))
    # Our summaries open with "<field> on the <object>", which a few catalog sentences happen to equal.
    for f, b in zip(df["Field for Column"].astype(str), df["Business Object for Table"].astype(str)):
        out.add(normalise(f"{f} on the {b}"))
    for t, c in zip(df["Table"].astype(str), df["Column"].astype(str)):   # ids such as "table.column->other"
        out.add(normalise(f"{t} {c}"))
    return out


def hashes(xlsx: Path, out: Path = HASHES) -> int:
    names = catalog_names(xlsx)
    frags = {s for d in read_originals(xlsx).values() for s in sentences(d) if s not in names}
    hs = sorted({digest(s) for s in frags})
    # Prefix digests (first MIN_WORDS words) let the scanner slide over every word position cheaply, and the length
    # list says which window sizes to try, so a sentence is found anywhere inside a longer string.
    prefixes = sorted({digest(" ".join(s.split()[:MIN_WORDS])) for s in frags})
    lengths = sorted({len(s.split()) for s in frags})
    out.write_text("# MAP-032: SHA-256 of each normalised catalog description and fragment (>= %d words; summaries.sentences).\n"
                   "# Regenerate: python3 pipeline/summaries.py hashes <private>/workday_core_catalog.xlsx\n" % MIN_WORDS
                   + "# lengths: " + ",".join(map(str, lengths)) + "\n"
                   + "\n".join(hs) + "\n" + "\n".join("p " + h for h in prefixes) + "\n")
    print(f"{out}: {len(hs)} hashes, {len(prefixes)} prefixes")
    return 0


class Hashes:
    def __init__(self, full=(), prefixes=(), lengths=()):
        self.full, self.prefixes, self.lengths = set(full), set(prefixes), sorted(lengths)

    def __contains__(self, h):
        return h in self.full

    def __len__(self):
        return len(self.full)

    def find(self, normalised: str):
        """Every catalog fragment inside this normalised text, at any word position."""
        words = normalised.split()
        for i in range(len(words) - MIN_WORDS + 1):
            if digest(" ".join(words[i:i + MIN_WORDS])) not in self.prefixes:
                continue
            for n in self.lengths:
                if i + n > len(words):
                    break
                w = " ".join(words[i:i + n])
                if digest(w) in self.full:
                    yield w

    @classmethod
    def of(cls, fragments):
        fr = list(fragments)
        return cls({digest(f) for f in fr}, {digest(" ".join(f.split()[:MIN_WORDS])) for f in fr},
                   {len(f.split()) for f in fr})


def load_hashes(path: Path = HASHES) -> Hashes:
    full, pre, lengths = set(), set(), set()
    for l in path.read_text().splitlines():
        l = l.strip()
        if l.startswith("# lengths:"):
            lengths = {int(x) for x in l.split(":", 1)[1].split(",") if x.strip()}
        elif l.startswith("p "):
            pre.add(l[2:])
        elif l and not l.startswith("#"):
            full.add(l)
    return Hashes(full, pre, lengths)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["apply"] and len(a) == 2:
        sys.exit(apply(Path(a[1])))
    if a[:1] == ["originals"] and len(a) == 3:
        sys.exit(originals(Path(a[1]), Path(a[2])))
    if a[:1] == ["hashes"] and len(a) in (2, 3):
        sys.exit(hashes(Path(a[1]), *(Path(x) for x in a[2:])))
    sys.exit(__doc__)
