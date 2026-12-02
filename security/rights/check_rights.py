#!/usr/bin/env python3
"""SEC-019: every published file and every source has a rights row.

    python3 security/rights/check_rights.py            # exit 1 with the reasons when the register falls short

Checks:
- every file in the working tree (tracked, or new and not ignored) matches a `files` row. The repository is public, so
  every file in it is published. When several rows match, a row other than the catch-all F-OURS wins;
- every file in the public site's allow-list (pipeline/publish.json), mcp/data/map.json.gz and pipeline/source/ matches
  a row of its own, not only the catch-all F-OURS, so a new data file needs a decision. The raw source exports are not
  in the repository (SEC-035): pipeline/source/ holds only SOURCES.json, which names them with their hashes;
- every pipeline/source/SOURCES.json entry has a source row, through the file row that covers it;
- no file matches a row whose decision is `private` (kept in the private project store, SEC-039), and no file anywhere
  has a private export's file name (any case) or the size and sha256 SOURCES.json records for a raw export. Unlike a
  withdrawn file, its name may appear in text such as SOURCES.json and data/manifest.json, which record what a build
  read. Every SOURCES.json entry must be covered by a private row. Only files in the working tree (tracked, or new and
  not ignored) are checked;
- every source named in kb/, blueprint/ and the published data/ maps to a source row: the source columns of CSV and
  parquet files (`source`, `sources`, `answer_source`, `link_origin`, `source_note`, `*_source` for bp, approve,
  initiate and view), JSON `source` and `sources` values, and the host of every link in a CSV, MD, JSON, parquet or
  text file. A KB that cites a course manual needs the S-EDU row;
- a CSV or JSON file anywhere whose source column names a Workday source is covered by a row other than F-OURS;
- no file matches a row whose decision is `withdraw`, and no stem of a withdrawn file name appears inside
  mcp/data/map.json.gz or a published data/ file (cell-level scanning for tenant data is SEC-003's
  pipeline/scan_public.py);
- every row has a known decision other than `pending` (SEC-044: the owner decided every row on 2026-12-02) and its
  patterns compile; rows with `unknown` commercial use or unconfirmed terms name an owner and a review
  date (a review date in the past is reported as a warning);
- until signoff.json names a person and a date, no row is cleared for commercial use unless its `terms` are an open
  source licence as the whole field (our own Apache 2.0 work, MIT, BSD), and the README and the NOTICE say 'not cleared for commercial use';
- the LICENSE is the Apache License 2.0 (the owner's choice for the project's own work, 2026-12-02).
"""
import csv
import datetime
import fnmatch
import gzip
import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'security' / 'rights'
DECISIONS = {'publish', 'rewrite', 'withdraw', 'pending', 'private'}
COMMERCIAL = {'cleared', 'not-cleared', 'unknown'}
CATCH_ALL = 'F-OURS'
NOT_CLEARED = 'not cleared for commercial use'
# A row may be cleared before the sign-off only when its terms are an open source licence.
OPEN_LICENCE = re.compile(r'(Ours: )?(Apache License 2\.0|MIT licen[cs]e|BSD licen[cs]e)')   # the whole terms field
# Workday-derived data in a file only the catch-all covers needs a row: these source rows are not Workday's.
NOT_WORKDAY = {'S-OURS', 'S-WEB-LINKS', 'S-CITATIONS'}
SOURCE_COLS = re.compile(r'^(sources?|answer_source|link_origin|source_note|(bp|approve|approving|initiate|view)_source)$',
                         re.I)
URL = re.compile(r'https?://([^\s,;"\'<>|)\]}`]+)')
TEXT = ('.csv', '.md', '.json', '.txt', '.yml', '.yaml')
SCAN = ('kb', 'blueprint', 'data')
SKIP = ('kb/tests/',)
# Columns that hold free-text citations rather than source names: each cell maps to the token 'public citation'.
CITATIONS = {('data/health_checks.parquet', 'source')}


def load(path=HERE / 'register.csv'):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def patterns(row, root=ROOT):
    """`;`-separated patterns; `@name.txt` reads one glob per line from security/rights/name.txt."""
    out = []
    for p in row['patterns'].split(';'):
        p = p.strip()
        if p.startswith('@'):
            out += _pattern_file(str(root / 'security' / 'rights' / p[1:]))
        elif p:
            out.append(p)
    return out


@lru_cache(maxsize=None)
def _pattern_file(path):
    """One glob per line; '#' starts a comment, on its own line or after a glob."""
    lines = Path(path).read_text(encoding='utf-8').splitlines()
    return [x.split('#', 1)[0].strip() for x in lines if x.split('#', 1)[0].strip()]


@lru_cache(maxsize=None)
def _glob_re(pattern):
    """Glob to regex: `**/` is any number of folders, `**` anything, `*` and `?` stay inside one folder.

    Brackets are literal (no `[abc]` classes), unlike fnmatch."""
    out, i = '', 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out, i = out + '(?:.*/)?', i + 3
        elif pattern.startswith('**', i):
            out, i = out + '.*', i + 2
        elif pattern[i] == '*':
            out, i = out + '[^/]*', i + 1
        elif pattern[i] == '?':
            out, i = out + '[^/]', i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r'\Z')


def matches(path, pattern):
    return bool(_glob_re(pattern).match(path))


def tracked(root=ROOT):
    """Tracked files plus new files git does not ignore, so a local run sees what CI will see."""
    out = subprocess.run(['git', 'ls-files', '-z', '-c', '-o', '--exclude-standard'], cwd=root,
                         capture_output=True, check=True).stdout
    return sorted({p for p in out.decode().split('\0') if p and (root / p).exists()})


def published(root=ROOT):
    cfg = json.loads((root / 'pipeline' / 'publish.json').read_text())
    files = list(cfg.get('files', []))
    for d, globs in (cfg.get('dirs') or {}).items():
        for f in sorted((root / d).glob('*')) if (root / d).is_dir() else []:
            if any(fnmatch.fnmatch(f.name, g) for g in globs):
                files.append(f'{d}/{f.name}')
    return files + ['mcp/data/map.json.gz']


def source_tokens(value):
    """The sources one `source` cell names: 'catalog(domain,tables); inferred(groups)' -> catalog, inferred.

    Brackets hold field lists or confidence notes, so they are dropped; a URL is left to the link-host scan."""
    value = re.sub(r'\([^)]*\)', '', value or '').lower()
    for part in re.split(r'[+;,]|\s+\+\s+', value):
        part = part.strip().strip('\'"[] ')
        if not part or '://' in part:
            continue
        token = re.split(r'[:=]|\s+\(', part, maxsplit=1)[0].strip()
        if token and not re.fullmatch(r'[\d.\s-]+|none|nan', token):
            yield token


def _host_key(rest):
    """A link's source key: the host, a GitHub repository, or a Workday path that is its own source."""
    host, _, path = rest.partition('/')
    host = host.lower().split(':')[0]
    if host in ('github.com', 'raw.githubusercontent.com'):   # a repository is its own source
        return 'github.com/' + '/'.join(path.split('/')[:2])
    if host == 'community.workday.com' and path.startswith('sites/default/files/'):
        return 'community.workday.com/sites/default/files'   # the public API directory's file hosting
    if host == 'doc.workday.com' and path.startswith('workday-education/'):
        return 'doc.workday.com/workday-education'           # course manuals
    return host


def _walk_json(o, add):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ('source', 'sources'):
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, str):
                        for t in source_tokens(x):
                            add(t)
            _walk_json(v, add)
    elif isinstance(o, list):
        for v in o:
            _walk_json(v, add)


def _parquet_cells(f):
    """(column, value) for the source columns and link-bearing cells of a parquet file."""
    try:
        import duckdb
    except ImportError:
        raise RuntimeError('duckdb is needed to scan the published parquet files (pip install duckdb)')
    con = duckdb.connect()
    cols = [c[0] for c in con.execute(f"describe select * from read_parquet('{f}')").fetchall()
            if c[1] == 'VARCHAR']
    out = []
    for c in cols:
        q = f'select distinct "{c}" from read_parquet(\'{f}\') where "{c}" is not null'
        if not SOURCE_COLS.match(c):
            q += f' and "{c}" like \'%://%\''
        out += [(c, v) for (v,) in con.execute(q).fetchall()]
    return out


def kb_sources(root=ROOT):
    """{source token or link host: first file that names it} from kb/, blueprint/ and the published data/."""
    found = {}
    for top in SCAN:
        for f in sorted((root / top).rglob('*')):
            rel = str(f.relative_to(root))
            if not f.is_file() or rel.startswith(SKIP) or (top == 'data' and f.suffix not in ('.json', '.parquet')):
                continue

            def add(token, rel=rel):
                found.setdefault(token, rel)

            if f.suffix == '.parquet':
                for c, v in _parquet_cells(f):
                    if (rel, c) in CITATIONS:
                        add('public citation')
                    elif SOURCE_COLS.match(c):
                        for t in source_tokens(v):
                            add(t)
                    for m in URL.finditer(v):
                        add(_host_key(m.group(1)))
                continue
            if f.suffix not in TEXT:
                continue
            text = f.read_text(encoding='utf-8', errors='ignore')
            if f.suffix == '.csv':
                for r in csv.DictReader(text.splitlines()):
                    for k, v in r.items():
                        if k and v and isinstance(v, str) and SOURCE_COLS.match(k.strip()):
                            for t in source_tokens(v):
                                add(t)
            if f.suffix == '.json':
                try:
                    _walk_json(json.loads(text), add)
                except ValueError:
                    pass
            for m in URL.finditer(text):
                add(_host_key(m.group(1)))
            if top == 'kb' and re.search(r'course manual', text, re.I):
                add('course manual')
    return found


def file_sources(root, p):
    """Source tokens named in the source columns of one CSV or JSON file."""
    toks = set()
    text = (root / p).read_text(encoding='utf-8', errors='ignore')
    if p.endswith('.csv'):
        try:
            for r in csv.DictReader(text.splitlines()):
                for k, v in r.items():
                    if k and isinstance(v, str) and SOURCE_COLS.match(k.strip()):
                        toks.update(source_tokens(v))
        except csv.Error:
            pass
    else:
        try:
            _walk_json(json.loads(text), toks.add)
        except ValueError:
            pass
    return toks


def suggest(p):
    """The exact change that registers a new published file."""
    stem = PurePosixPath(p).stem
    if p.startswith('data/'):
        return (f"if it is built from the knowledge bases like the other data files, add the line 'data/{stem}.*' to "
                f"security/rights/data_files.txt (F-DATA); otherwise add a row with its own origin and decision")
    if p.startswith('pipeline/source/'):
        return (f"add a files row for {p} in security/rights/register.csv naming its source row, the terms and a "
                f"decision (private for a raw export kept in the private project store, SEC-039; otherwise publish, "
                f"rewrite or withdraw as the owner decides; pending is refused, SEC-044)")
    return f"add ';{p}' to the row that covers its kind of file in security/rights/register.csv (F-SITE for site code)"


def rows_for(p, frows, root=ROOT):
    """The rows that decide a file: any matching row other than the catch-all wins over it."""
    hits = [r for r in frows if any(matches(p, g) for g in patterns(r, root))]
    own = [r for r in hits if r['id'] != CATCH_ALL]
    return own or hits


def _withdrawn_stems(frows, root):
    stems = set()
    for r in frows:
        if r['publish_decision'] == 'withdraw':
            for g in patterns(r, root):
                name = PurePosixPath(g).name
                if '*' not in name and '?' not in name:
                    stems.add(PurePosixPath(name).stem)
    return sorted(stems)


def _published_text(root, p):
    f = root / p
    if not f.is_file():
        return ''
    if f.suffix == '.gz':
        return gzip.decompress(f.read_bytes()).decode('utf-8', errors='ignore')
    if f.suffix == '.parquet':
        try:
            import duckdb
        except ImportError:
            return ''   # kb_sources has already reported the missing duckdb
        return ' '.join(c[0] for c in duckdb.sql(f"describe select * from read_parquet('{f}')").fetchall())
    if f.suffix in ('.json', '.csv', '.txt'):
        return f.read_text(encoding='utf-8', errors='ignore')
    return ''


def _private_marks(frows, root):
    """Lower-case file names of the raw exports (SOURCES.json keys and the exact file names of private rows under
    pipeline/source/), and the {bytes: {sha256}} SOURCES.json records for them. Private rows elsewhere (tenant-derived
    files, copied schemas) are matched by their paths only, since their file names are ordinary."""
    names = set()
    for r in frows:
        if r['publish_decision'] == 'private':
            for g in patterns(r, root):
                name = PurePosixPath(g).name
                if g.startswith('pipeline/source/') and '*' not in name and '?' not in name:
                    names.add(name.lower())
    hashes = {}
    sources_json = root / 'pipeline' / 'source' / 'SOURCES.json'
    for n, meta in (json.loads(sources_json.read_text()) if sources_json.exists() else {}).items():
        names.add(n.lower())
        if isinstance(meta, dict) and meta.get('sha256') and str(meta.get('bytes', '')).isdigit():
            hashes.setdefault(int(meta['bytes']), set()).add(meta['sha256'])
    return names, hashes


def _same_bytes(f, hashes):
    """True when the file has the size and sha256 of a raw export; only same-size files are hashed."""
    try:
        size = f.stat().st_size
    except OSError:
        return False
    if size not in hashes or not f.is_file():
        return False
    import hashlib
    return hashlib.sha256(f.read_bytes()).hexdigest() in hashes[size]


def check(root=ROOT, rows=None, files=None, kb=None, signoff=None, today=None, warnings=None):
    rows = rows if rows is not None else load(root / 'security' / 'rights' / 'register.csv')
    files = files if files is not None else tracked(root)
    today = today or datetime.date.today().isoformat()
    warnings = warnings if warnings is not None else []
    bad = []
    ids = [r['id'] for r in rows]
    if len(ids) != len(set(ids)):
        bad.append('register ids repeat')
    usable = []
    for r in rows:
        if r['kind'] not in ('source', 'files'):
            bad.append(f"{r['id']}: kind must be source or files")
        if r['publish_decision'] not in DECISIONS:
            bad.append(f"{r['id']}: publish_decision must be one of {sorted(DECISIONS)}")
        if r['commercial_use'] not in COMMERCIAL:
            bad.append(f"{r['id']}: commercial_use must be one of {sorted(COMMERCIAL)}")
        if r['publish_decision'] == 'pending':
            bad.append(f"{r['id']}: pending; every row records the owner's decision (SEC-044)")
        open_item = r['publish_decision'] == 'pending' or r['commercial_use'] == 'unknown' or 'not confirmed' in r['terms']
        date = r['review_by'].strip()
        if open_item and not (r['owner'].strip() and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date)):
            bad.append(f"{r['id']}: an open row needs an owner and a review_by date")
        elif open_item and date < today:
            warnings.append(f"{r['id']}: review_by {date} has passed; review the row and set a new date")
        try:
            if r['kind'] == 'source':
                re.compile(r['patterns'])
            else:
                patterns(r, root)
        except (re.error, OSError) as e:
            bad.append(f"{r['id']}: patterns do not load ({e})")
            continue
        usable.append(r)
    frows = [r for r in usable if r['kind'] == 'files']
    srows = [r for r in usable if r['kind'] == 'source']
    private_names, private_hashes = _private_marks(frows, root)
    for p in files:
        decide = rows_for(p, frows, root)
        if not any(r['publish_decision'] == 'private' for r in decide):
            # A copy of a private export under another path, name case or folder is still the export. (SEC-039)
            if PurePosixPath(p).name.lower() in private_names:
                bad.append(f"{p}: has the name of a private export ({PurePosixPath(p).name}), so it must not be in "
                           f"the repository under any path")
            elif _same_bytes(root / p, private_hashes):
                bad.append(f"{p}: is byte for byte a private export named in pipeline/source/SOURCES.json, so it must "
                           f"not be in the repository under any name")
        if not decide:
            bad.append(f'{p}: no register row covers this file')
        for r in decide:
            if r['publish_decision'] == 'withdraw':
                bad.append(f"{p}: {r['id']} is withdrawn, so the file must not be in the repository")
            elif r['publish_decision'] == 'private':
                bad.append(f"{p}: {r['id']} is kept in the private store, so the file must not be in the repository")
    strict = [p for p in published(root) if (root / p).exists()]
    strict += [p for p in files if p.startswith('pipeline/source/')]
    stems = _withdrawn_stems(frows, root)
    for p in sorted(set(strict)):
        own = [r for r in rows_for(p, frows, root) if r['id'] != CATCH_ALL]
        if not own:
            bad.append(f'{p}: published or a source export, so it needs a row of its own (not only {CATCH_ALL}); '
                       + suggest(p))
        elif any(r['publish_decision'] == 'withdraw' for r in own):
            bad.append(f'{p}: published but withdrawn')
        elif p not in files and any(r['publish_decision'] == 'private' for r in own):
            bad.append(f'{p}: published but private')
        text = _published_text(root, p) if stems else ''
        for s in stems:
            if s in text:
                bad.append(f'{p}: holds {s!r}, the name of a withdrawn tenant export')
    sources_json = root / 'pipeline' / 'source' / 'SOURCES.json'
    names = json.loads(sources_json.read_text()) if sources_json.exists() else {}
    for n in names:
        if not any(r['id'] != CATCH_ALL and any(matches(f'pipeline/source/{n}', g) for g in patterns(r, root))
                   for r in frows):
            bad.append(f'pipeline/source/{n}: SOURCES.json names it but no register row covers it')
        elif not any(r['publish_decision'] == 'private' for r in rows_for(f'pipeline/source/{n}', frows, root)):
            bad.append(f'pipeline/source/{n}: SOURCES.json names a raw export, so its row must be private (SEC-039)')
    workday = [r for r in srows if r['id'] not in NOT_WORKDAY]
    for p in files:
        if not p.endswith(('.csv', '.json')) or p.startswith(SKIP + ('tests/',)) or not (root / p).is_file():
            continue
        if [r['id'] for r in rows_for(p, frows, root)] != [CATCH_ALL]:
            continue
        wd = sorted(t for t in file_sources(root, p) if any(re.search(r['patterns'], t) for r in workday))
        if wd:
            bad.append(f"{p}: names Workday sources ({', '.join(wd[:3])}) but only {CATCH_ALL} covers it; add it to "
                       f"F-WORKDAY-DERIVED (facts from Workday sources), F-WORKDAY-SCHEMAS (copied schemas) or its own row")
    try:
        kb = kb if kb is not None else kb_sources(root)
    except RuntimeError as e:
        bad.append(str(e))
        kb = {}
    for token, where in sorted(kb.items()):
        if not any(re.search(r['patterns'], token) for r in srows):
            bad.append(f'{where}: the source {token!r} has no source row in the register '
                       f'(add it to the patterns of the row it comes from, or add a row)')
    signoff = signoff if signoff is not None else json.loads((root / 'security' / 'rights' / 'signoff.json').read_text())
    if not (signoff.get('name') and signoff.get('date')):
        for r in rows:
            if r['commercial_use'] == 'cleared' and not OPEN_LICENCE.fullmatch(r['terms'].strip()):
                bad.append(f"{r['id']}: cleared for commercial use before the legal sign-off "
                           f"(only rows whose terms are an open source licence may be)")
        for doc in ('README.md', 'NOTICE'):
            if NOT_CLEARED not in (root / doc).read_text(errors='ignore').lower() if (root / doc).exists() else True:
                bad.append(f"{doc}: must say '{NOT_CLEARED}' until the legal sign-off is recorded")
    lic = (root / 'LICENSE').read_text(errors='ignore') if (root / 'LICENSE').exists() else ''
    if 'Apache License' not in lic or 'Version 2.0, January 2004' not in lic:
        bad.append('LICENSE: must be the Apache License 2.0 (owner decision, 2026-12-02)')
    return bad


def main(argv):
    warnings = []
    bad = check(warnings=warnings)
    for w in warnings:
        print('warning:', w)
    for b in bad:
        print(b)
    if bad:
        print(f'rights register: {len(bad)} problem(s); see security/rights/README.md')
        return 1
    rows = load()
    print(f"rights register OK: {sum(r['kind'] == 'source' for r in rows)} sources, "
          f"{sum(r['kind'] == 'files' for r in rows)} file groups, {len(tracked())} files covered")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
