#!/usr/bin/env python3
"""SEC-019: every published file and every source has a rights row.

    python3 security/rights/check_rights.py            # exit 1 with the reasons when the register falls short

Checks:
- every file git tracks matches a `files` row (the repository is public, so every file in it is published);
- every file in the public site's allow-list (pipeline/publish.json), mcp/data/map.json.gz and pipeline/source/ matches
  a row of its own, not only the catch-all F-OURS, so a new data file or source export needs a decision;
- every pipeline/source/SOURCES.json entry has a source row, through the file row that covers it;
- every source a knowledge base snapshot names (its `source` cells and its `source_url` hosts) maps to a source row,
  and a KB that cites a course manual has the S-EDU row;
- no tracked file matches a row whose decision is `withdraw`;
- every row has a known decision; `pending` and `unknown` rows name an owner and a review date;
- until signoff.json names a person and a date, no row is cleared for commercial use except third-party open source,
  and the README and the NOTICE say 'not cleared for commercial use'.
- the LICENSE is the Apache License 2.0 (the owner's choice for the project's own work, 2026-12-02).
"""
import csv
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'security' / 'rights'
DECISIONS = {'publish', 'rewrite', 'withdraw', 'pending'}
COMMERCIAL = {'cleared', 'not-cleared', 'unknown'}
CATCH_ALL = 'F-OURS'
NOT_CLEARED = 'not cleared for commercial use'


def load(path=HERE / 'register.csv'):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def patterns(row):
    return [p.strip() for p in row['patterns'].split(';') if p.strip()]


def matches(path, pattern):
    return PurePosixPath(path).full_match(pattern)


def tracked(root=ROOT):
    out = subprocess.run(['git', 'ls-files', '-z'], cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode().split('\0') if p]


def published(root=ROOT):
    cfg = json.loads((root / 'pipeline' / 'publish.json').read_text())
    files = list(cfg.get('files', []))
    for d, globs in (cfg.get('dirs') or {}).items():
        for f in sorted((root / d).glob('*')) if (root / d).is_dir() else []:
            if any(fnmatch.fnmatch(f.name, g) for g in globs):
                files.append(f'{d}/{f.name}')
    return files + ['mcp/data/map.json.gz']


def source_tokens(value):
    """The sources one KB `source` cell names: 'catalog(domain,tables); inferred(groups)' -> catalog, inferred."""
    value = re.sub(r'\([^)]*\)', '', value or '').lower()
    for part in re.split(r'[+;,]', value):
        part = part.strip()
        if part:
            yield re.split(r'[:=.]|\s+\(', part, maxsplit=1)[0].strip()


def kb_sources(root=ROOT):
    """{token or host: first file that names it} from the KB snapshots."""
    found = {}
    for f in sorted((root / 'kb' / 'snapshot').rglob('*')):
        if f.suffix == '.csv':
            with open(f, newline='', encoding='utf-8') as fh:
                for r in csv.DictReader(fh):
                    for k, v in r.items():
                        if not k or not v:
                            continue
                        if k.lower() == 'source':
                            for t in source_tokens(v):
                                found.setdefault(t, str(f.relative_to(root)))
                        for m in re.finditer(r'https?://([^\s,;")\]]+)', v):
                            found.setdefault(_host_key(m.group(1)), str(f.relative_to(root)))
        if f.suffix in ('.csv', '.md', '.json') and re.search(r'course manual', f.read_text(errors='ignore'), re.I):
            found.setdefault('course manual', str(f.relative_to(root)))
    return found


def _host_key(rest):
    host, _, path = rest.partition('/')
    if host.lower() in ('github.com', 'raw.githubusercontent.com'):   # a repository is its own source
        host = 'github.com'
        return 'github.com/' + '/'.join(path.split('/')[:2])
    return host.lower()


def check(root=ROOT, rows=None, files=None, kb=None, signoff=None):
    rows = rows if rows is not None else load(root / 'security' / 'rights' / 'register.csv')
    files = files if files is not None else tracked(root)
    bad = []
    ids = [r['id'] for r in rows]
    if len(ids) != len(set(ids)):
        bad.append('register ids repeat')
    for r in rows:
        if r['kind'] not in ('source', 'files'):
            bad.append(f"{r['id']}: kind must be source or files")
        if r['publish_decision'] not in DECISIONS:
            bad.append(f"{r['id']}: publish_decision must be one of {sorted(DECISIONS)}")
        if r['commercial_use'] not in COMMERCIAL:
            bad.append(f"{r['id']}: commercial_use must be one of {sorted(COMMERCIAL)}")
        open_item = r['publish_decision'] == 'pending' or r['commercial_use'] == 'unknown' or 'not confirmed' in r['terms']
        if open_item and not (r['owner'].strip() and re.fullmatch(r'\d{4}-\d{2}-\d{2}', r['review_by'].strip())):
            bad.append(f"{r['id']}: an open row needs an owner and a review_by date")
    frows = [r for r in rows if r['kind'] == 'files']
    srows = [r for r in rows if r['kind'] == 'source']
    for p in files:
        hits = [r for r in frows if any(matches(p, g) for g in patterns(r))]
        if not hits:
            bad.append(f'{p}: no register row covers this file')
        for r in hits:
            if r['publish_decision'] == 'withdraw':
                bad.append(f"{p}: {r['id']} is withdrawn, so the file must not be in the repository")
    strict = [p for p in published(root) if (root / p).exists()]
    strict += [p for p in files if p.startswith('pipeline/source/')]
    for p in sorted(set(strict)):
        own = [r for r in frows if r['id'] != CATCH_ALL and any(matches(p, g) for g in patterns(r))]
        if not own:
            bad.append(f'{p}: published or a source export, so it needs a row of its own (not only {CATCH_ALL})')
        elif any(r['publish_decision'] == 'withdraw' for r in own):
            bad.append(f'{p}: published but withdrawn')
    names = json.loads((root / 'pipeline' / 'source' / 'SOURCES.json').read_text())
    for n in names:
        if not any(r['id'] != CATCH_ALL and any(matches(f'pipeline/source/{n}', g) for g in patterns(r)) for r in frows):
            bad.append(f'pipeline/source/{n}: SOURCES.json names it but no register row covers it')
    kb = kb if kb is not None else kb_sources(root)
    for token, where in sorted(kb.items()):
        if not any(re.search(r['patterns'], token) for r in srows):
            bad.append(f'{where}: the source {token!r} has no source row in the register')
    signoff = signoff if signoff is not None else json.loads((root / 'security' / 'rights' / 'signoff.json').read_text())
    if not (signoff.get('name') and signoff.get('date')):
        for r in rows:
            if r['commercial_use'] == 'cleared' and 'open source' not in r['notes'].lower():
                bad.append(f"{r['id']}: cleared for commercial use before the legal sign-off")
        for doc in ('README.md', 'NOTICE'):
            if NOT_CLEARED not in (root / doc).read_text(errors='ignore').lower() if (root / doc).exists() else True:
                bad.append(f"{doc}: must say '{NOT_CLEARED}' until the legal sign-off is recorded")
    lic = (root / 'LICENSE').read_text(errors='ignore') if (root / 'LICENSE').exists() else ''
    if 'Apache License' not in lic or 'Version 2.0, January 2004' not in lic:
        bad.append('LICENSE: must be the Apache License 2.0 (owner decision, 2026-12-02)')
    return bad


def main(argv):
    bad = check()
    for b in bad:
        print(b)
    if bad:
        print(f'rights register: {len(bad)} problem(s); see security/rights/README.md')
        return 1
    rows = load()
    print(f"rights register OK: {sum(r['kind'] == 'source' for r in rows)} sources, "
          f"{sum(r['kind'] == 'files' for r in rows)} file groups, {len(tracked())} tracked files covered")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
