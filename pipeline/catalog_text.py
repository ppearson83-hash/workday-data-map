"""MAP-032: find Workday catalog description text in the files the public site serves.

    python3 pipeline/catalog_text.py [--source <workday_core_catalog.xlsx>] [paths...]

Without --source it compares every string (and every sentence in it) against pipeline/catalog_text_hashes.txt,
which holds SHA-256 digests only, so CI can run it with no Workday text in the repository. With the private
export it also looks for each description as a plain substring. Exit 1 on any hit.
Default paths: everything pipeline/publish.json publishes plus the files the Worker and functions bundle (BUNDLED).
--tracked scans every file git tracks instead (MAP-033: the knowledge base snapshots and any other file in the public
repository), minus the reviewed exceptions in ALLOWED.
"""
import gzip
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import summaries  # noqa: E402

ROOT = summaries.ROOT
IDENT = re.compile(r"^[\w./@:-]+$")
WINDOW_WORDS = 8     # mid-string matches: long enough to be prose, not a name
SUBSTRING_WORDS = 7   # substring mode: only distinctive prose; shorter phrases are mostly names joined up


# Served by the Worker without being listed under publish.json's files and dirs.
BUNDLED = ["mcp/server.js", "mcp/live.js", "mcp/data/map.json.gz", "health/*.mjs", "health/packs/*.mjs",
           "connections/*.mjs", "nl2sql/*.mjs", "worker/*.js"]


def published_paths():
    """Everything pipeline/publish.json sends to the public site, plus what the Worker and functions bundle."""
    cfg = json.loads((ROOT / "pipeline/publish.json").read_text())
    out = set()
    for f in cfg.get("files", []):
        out.add(ROOT / f)
    for d, pats in cfg.get("dirs", {}).items():
        for pat in pats:
            out.update((ROOT / d).glob(pat))
    for pat in BUNDLED:
        out.update(ROOT.glob(pat))
    return sorted(p for p in out if p.is_file())


# MAP-033: every tracked file is scanned, not only what the site publishes. Binary formats are skipped.
BINARY = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".svg", ".woff", ".woff2", ".pdf", ".zip", ".xlsx", ".wasm", ".ttf",
          ".otf", ".db", ".sqlite", ".pem", ".enc", ".age")
# Matches that are not catalog text: (file, normalised phrase digest) -> why. Keep this list short and reviewed.
ALLOWED = {
    ("kb/snapshot/finance/apis/operations.csv", "0eacf01b76b4a44875eef4fcc0e3cbed3ec8c9249bd9e1568b8c66277d7a383c"):
        "Workday's public API directory description of Get_Miscellaneous_Payment_Requests shares an 8-word phrase "
        "with a catalog column description; it is not copied from the catalog. It is Workday's wording from the "
        "public web services directory, covered by rights row S-API-DIR (security/rights/register.csv). Found by "
        "the hash scan, so CI checks it is still live",
    ("kb/snapshot/finance/apis/op_fields.csv", "62bc9e36a266b75cf1f73ddb101936e7baad17fdbdb8dafe06e898f1bc68f592"):
        "a web service field path (Default_Payment_Type_for_Ad_Hoc_Payments_Reference) reads, once split into words, "
        "like a short catalog description; it is an operation's field name, which stays public as a fact. Found "
        "only by the plain-substring scan against the private export (never by the hash scan in CI), so it is "
        "checked for staleness only where the export is mounted",
}

# Exceptions the hash scan cannot find: they come only from the plain-substring scan against the private export.
PRIVATE_ONLY = {("kb/snapshot/finance/apis/op_fields.csv",
                 "62bc9e36a266b75cf1f73ddb101936e7baad17fdbdb8dafe06e898f1bc68f592")}


def tracked_paths():
    """Every file git tracks in the repository (MAP-033), minus binary formats. Falls back to the published paths
    plus kb/snapshot when git is not available."""
    import subprocess
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode()
        names = [n for n in out.split("\0") if n]
    except (OSError, subprocess.CalledProcessError):
        return sorted(set(published_paths()) | {p for p in (ROOT / "kb/snapshot").rglob("*") if p.is_file()})
    return sorted(p for p in (ROOT / n for n in names) if p.is_file() and not p.name.lower().endswith(BINARY))


def without_allowed(hits):
    return [(f, s) for f, s in hits if (f, summaries.digest(s)) not in ALLOWED]


def _walk(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for k, x in v.items():
            yield from _walk(k)
            yield from _walk(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _walk(x)


def strings(path: Path):
    """Every distinct string value in a published file."""
    name = path.name
    if name.endswith(".parquet") or name.endswith(".arrow"):
        import pyarrow as pa
        import pyarrow.parquet as pq
        if name.endswith(".parquet"):
            t = pq.read_table(path)
        else:
            with pa.ipc.open_stream(path.read_bytes()) as r:
                t = r.read_all()
        vals = set()
        for col in t.columns:
            vals.update(_walk(col.to_pylist()))
        return vals
    raw = gzip.decompress(path.read_bytes()) if name.endswith(".gz") else path.read_bytes()
    text = raw.decode("utf-8", "replace")
    try:
        return set(_walk(json.loads(text)))
    except json.JSONDecodeError:
        return {text}


def scan(paths, hashes, originals=None, names=frozenset()):
    hits = []
    needles = sorted({n for n in (summaries.normalise(d) for d in (originals or {}).values())
                      if len(n.split()) >= SUBSTRING_WORDS and n not in names})
    for p in paths:
        vals = strings(p)
        for v in vals:
            if IDENT.match(v):   # identifiers (table.column, Some_Field_Name) are names, which stay public
                continue
            found = list(hashes.find(summaries.normalise(v)))
            if found:
                # A short window inside a longer string is usually a name with words around it ("Do Not Send to
                # Recruiting System - Current"); count it only when it is a whole fragment or WINDOW_WORDS long.
                whole = set(summaries.sentences(v))
                hits += [(p, s) for s in found if s in whole or len(s.split()) >= WINDOW_WORDS]
        if needles:
            blob = "\n".join(summaries.normalise(v) for v in vals if not IDENT.match(v))
            hits += [(p, n) for n in needles if n in blob]
    return sorted(set((str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p), s) for p, s in hits))


def main(argv):
    src, tracked = None, False
    if argv[:1] == ["--tracked"]:
        tracked, argv = True, argv[1:]
    if argv[:1] == ["--source"]:
        src, argv = Path(argv[1]), argv[2:]
    paths = [Path(a).resolve() for a in argv] or (tracked_paths() if tracked else published_paths())
    originals = summaries.read_originals(src) if src else None
    names = summaries.catalog_names(src) if src else frozenset()
    hits = without_allowed(scan(paths, summaries.load_hashes(), originals, names))
    by_file = {}
    for f, s in hits:
        by_file.setdefault(f, []).append(s)
    for f, ss in by_file.items():
        print(f"{f}: {len(ss)} catalog sentences, e.g. {ss[0][:90]!r}")
    print(f"{len(paths)} files scanned, {len(hits)} catalog sentences found" + (" (hash and substring)" if src else " (hash)"))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
