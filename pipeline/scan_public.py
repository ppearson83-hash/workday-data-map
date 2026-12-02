"""SEC-003: scan everything the public site and the /mcp function serve for tenant data.

Usage: python pipeline/scan_public.py [--kb kb/snapshot] [target ...]
Default targets: public/ (built by pipeline/publish.mjs) and mcp/data/map.json.gz.

Checks every file name, every column/key name and every string value (Parquet and Arrow are read
cell by cell, JSON is walked, .gz is decompressed, text is read whole) against the rules in RULES.
A hit is allowed only when pipeline/publish_clearances.json clears it with a reason.
Exits 1 on any uncleared hit, so a planted worker name, e-mail, tenant host or row count fails the build.

--kb also reports the tenant-sourced parts of the knowledge-base copies (files with 'tenant' in the
name, tenant_* columns, rows with source=tenant). Those are never published: the report says why.
"""
import argparse, csv, fnmatch, gzip, hashlib, io, json, os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# (rule id, what it catches, where it applies, regex). where: value | header | filename
RULES = [
    ('email', 'e-mail address', 'value', r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}'),
    ('tenant_host', 'Workday tenant host name or tenant URL', 'value',
     r'(?i)\b(?:[a-z0-9-]+\.)*myworkday(?:gov)?\.com/[a-z0-9_]+|\b(?:[a-z0-9-]+\.)*wd\d+(?:-impl)?(?:-services\d*)?\.myworkday(?:gov)?\.com\b|\b[a-z0-9-]+\.myworkday(?:gov)?\.com\b'),
    ('tenant_name', 'tenant name such as acme_impl, acme_extdev, acme_preview', 'value',
     r'(?i)\b[a-z0-9]{3,}_(?:impl\d*|extdev|preview|sandbox\d*|gms|dpt\d*)\b'),
    ('workday_id', '32-hex Workday ID (WID) of an instance', 'value', r'\b[0-9a-f]{32}\b'),
    ('tenant_source', 'value that says it was read from a tenant (any field)', 'value',
     r'(?i)\bdemo tenant\b|\bimplementation tenant\b|\bin_tenant\b|\bsecurity policy exists in\b'),
    ('tenant_provenance', 'source/provenance field that names a tenant', 'source_value', r'(?i)\btenant\b'),
    ('person_field', 'column or key that holds people (worker, employee, user names, e-mail, phone)', 'header',
     r'(?i)^(?:worker|employee|person|user|contact|manager)_?(?:name|id|email|login)$|^(?:first|last|legal|preferred|full|given|family)_?name$|e_?mail|phone|^username$'),
    ('membership', 'column or key that holds security group membership', 'header',
     r'(?i)member|assigned_(?:users|workers|people|persons)|^(?:users|workers)$'),
    ('row_count', 'per-table row or instance count (only a tenant has these)', 'header',
     r'(?i)(?:row|record|instance|object)_?counts?$|^n_?(?:rows|records|instances)$|^num_rows$|^(?:rows|count)$'),
    ('tenant_column', 'tenant_* column or key', 'header', r'(?i)^tenant_|_tenant$'),
    ('tenant_file', "file name that says tenant or snapshot", 'filename', r'(?i)tenant|snapshot'),
    ('snapshot_marker', 'private snapshot manifest (assessment/snapshots/store.py, ASM-005)', 'value',
     r'wdmap-private-' + r'snapshot'),
]
COMPILED = [(rid, desc, where, re.compile(rx)) for rid, desc, where, rx in RULES]


def load_clearances(path):
    if not os.path.exists(path):
        return []
    return json.load(open(path))['clearances']


def cleared(clearances, rule, file, field, text):
    for c in clearances:
        if c['rule'] != rule or not fnmatch.fnmatch(file, c.get('file', '*')):
            continue
        if not fnmatch.fnmatch(field or '', c.get('field', '*')):
            continue
        if 'match' in c and not re.search(c['match'], text):
            continue
        return c
    return None


class Scan:
    def __init__(self, clearances, snapshot_hashes=None):
        self.clearances = clearances
        self.snapshot_hashes = snapshot_hashes or {}  # sha256 -> 'snapshot id/file' from the private store
        self.files = 0
        self.hits = []      # uncleared
        self.cleared = {}   # (rule, file, reason) -> count

    def check(self, where, file, field, text):
        if not isinstance(text, str) or not text:
            return
        for rid, desc, w, rx in COMPILED:
            if w == 'source_value':
                if where != 'value' or not re.search(r'(?i)source|provenance|origin', field or ''):
                    continue
            elif w != where:
                continue
            m = rx.search(text)
            if not m:
                continue
            c = cleared(self.clearances, rid, file, field, text)
            if c:
                k = (rid, file, field or '', c['reason'])
                self.cleared[k] = self.cleared.get(k, 0) + 1
            else:
                self.hits.append((rid, file, field, m.group(0)[:80], text[:160]))

    def snapshot_copy(self, rel, raw):
        hit = self.snapshot_hashes.get(hashlib.sha256(raw).hexdigest()) if len(raw) >= SNAPSHOT_MIN_BYTES else None
        if hit:  # a byte-for-byte copy of a stored snapshot file, whatever it is called (ASM-005)
            self.hits.append(('snapshot_file', rel, None, hit, 'same bytes as a private snapshot file'))

    def table(self, file, tbl):
        import pyarrow as pa
        for k, v in (tbl.schema.metadata or {}).items():   # schema metadata (e.g. pandas, custom keys)
            self.check('header', file, None, k.decode('utf-8', 'replace'))
            if k != b'pandas':
                self.check('value', file, k.decode('utf-8', 'replace'), v.decode('utf-8', 'replace'))
        for name in tbl.column_names:
            self.check('header', file, name, name)
            t = tbl.column(name).type
            if pa.types.is_integer(t) or pa.types.is_floating(t) or pa.types.is_boolean(t) or pa.types.is_temporal(t):
                continue
            # every other type (string, dictionary, list, struct, map) is walked value by value
            for v in tbl.column(name).to_pylist():
                self.json(file, v, name)

    def json(self, file, obj, field=None):
        if isinstance(obj, dict):
            for k, v in obj.items():
                self.check('header', file, k, k)
                self.json(file, v, k)
        elif isinstance(obj, (list, tuple)):
            for v in obj:
                self.json(file, v, field)
        elif isinstance(obj, str):
            self.check('value', file, field, obj)

    def file(self, path, rel):
        self.files += 1
        self.check('filename', rel, None, os.path.basename(rel))
        raw = open(path, 'rb').read()
        self.snapshot_copy(rel, raw)
        if rel.endswith('.gz'):
            raw = gzip.decompress(raw)
            self.snapshot_copy(rel, raw)
            rel_inner = rel[:-3]
        else:
            rel_inner = rel
        if rel_inner.endswith('.parquet'):
            import pyarrow.parquet as pq
            # read from the path: pq.read_table(BytesIO) can hang at interpreter exit (pyarrow 26)
            self.table(rel, pq.read_table(path if not rel.endswith('.gz') else pa_buffer(raw)))
        elif rel_inner.endswith('.arrow'):
            import pyarrow.ipc as ipc
            try:
                t = ipc.open_stream(io.BytesIO(raw)).read_all()
            except Exception:
                t = ipc.open_file(io.BytesIO(raw)).read_all()
            self.table(rel, t)
        elif rel_inner.endswith('.json'):
            self.json(rel, json.loads(raw))
        elif rel_inner.endswith('.csv'):
            rows = list(csv.reader(io.StringIO(raw.decode('utf-8', 'replace'))))
            hdr = rows[0] if rows else []
            for h in hdr:
                self.check('header', rel, h, h)
            for r in rows[1:]:
                for h, v in zip(hdr, r):
                    self.check('value', rel, h, v)
        else:
            text = raw.decode('utf-8', 'replace')
            for line in text.splitlines():
                self.check('value', rel, None, line)


SNAPSHOT_MIN_BYTES = 64  # empty and tiny files ({} or a bare header) match too much to mean a copy


def snapshot_hashes(store):
    """File hashes from the private snapshot store, when this machine has one (ASM-005). CI has none: there the
    marker rule and the file-name rule do the work."""
    out = {}
    if not store or not os.path.isdir(store):
        return out
    for d in sorted(os.listdir(store)):
        mp = os.path.join(store, d, 'snapshot.json')
        if os.path.isfile(mp):
            try:
                for f, h in json.load(open(mp, encoding='utf-8')).get('files', {}).items():
                    p = os.path.join(store, d, os.path.basename(f))
                    if os.path.isfile(p) and os.path.getsize(p) >= SNAPSHOT_MIN_BYTES:
                        out[h] = f'{d}/{f}'
            except (ValueError, OSError):
                continue
    return out


def pa_buffer(raw):
    import pyarrow as pa
    return pa.BufferReader(raw)


def walk(target):
    if os.path.isfile(target):
        yield target, os.path.relpath(target, ROOT)
        return
    for d, _, fs in os.walk(target):
        for f in sorted(fs):
            p = os.path.join(d, f)
            yield p, os.path.relpath(p, ROOT)


def kb_report(kb):
    """Tenant-sourced parts of the KB copies. None of them is published (pipeline/publish.json)."""
    out = []
    for d, _, fs in os.walk(kb):
        for f in sorted(fs):
            p = os.path.join(d, f)
            rel = os.path.relpath(p, ROOT)
            if re.search(r'(?i)tenant|snapshot', f):
                out.append((rel, 'file name says tenant/snapshot', 'not published'))
            if not f.endswith('.csv'):
                continue
            with open(p, newline='', encoding='utf-8', errors='replace') as fh:
                rows = list(csv.DictReader(fh))
            if not rows:
                continue
            tcols = [c for c in rows[0] if c and c.lower().startswith('tenant_') or c == 'in_tenant']
            n_src = sum(1 for r in rows if re.search(r'(?i)^tenant\b|;\s*tenant\b', r.get('source') or ''))
            if tcols:
                out.append((rel, f'tenant columns {", ".join(tcols)}', 'not published; pipeline/processes.py never reads the tenant group columns'))
            if n_src:
                out.append((rel, f'{n_src} rows with source=tenant', 'not published; their tenant group assignments are dropped by pipeline/processes.py, only the Workday-delivered BP type name is kept'))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('targets', nargs='*')
    ap.add_argument('--kb', help='knowledge-base copies to report on (not published)')
    ap.add_argument('--clearances', default=os.path.join(ROOT, 'pipeline', 'publish_clearances.json'))
    a = ap.parse_args(argv)
    # public/ plus everything the /mcp function bundles (vercel.json includeFiles)
    # public/ (required) plus everything the functions bundle (mcp/ and api/, see vercel.json includeFiles)
    targets = a.targets or [os.path.join(ROOT, 'public'), os.path.join(ROOT, 'mcp', 'data', 'map.json.gz'),
                            os.path.join(ROOT, 'mcp', 'server.js'), os.path.join(ROOT, 'mcp', 'live.js'), os.path.join(ROOT, 'api')]
    # the private /health function bundle: code and the trimmed catalogue (catalogue.mjs, the module the function
    # imports, and catalogue.json it is generated from). health/packs/index.mjs (generated from health/packs/*.json) is
    # bundled too but holds tenant-observed ids until packs get a per-tenant mapping file (tenant-health follow-up);
    # it is never served: the page gets check ids, titles and results only, never a pack's queries.
    targets += [os.path.join(ROOT, 'health', f) for f in sorted(os.listdir(os.path.join(ROOT, 'health')))
                if f.endswith('.mjs') or f == 'catalogue.json'] if os.path.isdir(os.path.join(ROOT, 'health')) else []
    if not a.targets and not os.path.exists(os.path.join(ROOT, 'mcp', 'live.js')):
        targets.remove(os.path.join(ROOT, 'mcp', 'live.js'))
    for t in targets:
        if not os.path.exists(t):
            print(f'scan_public: {t} does not exist (run node pipeline/publish.mjs first)', file=sys.stderr)
            return 2
    s = Scan(load_clearances(a.clearances), snapshot_hashes(os.environ.get('WDMAP_SNAPSHOT_DIR')))
    for t in targets:
        for p, rel in walk(t):
            s.file(p, rel)

    print(f'Scanned {s.files} published files in: {", ".join(os.path.relpath(t, ROOT) for t in targets)}')
    print(f'Rules checked ({len(RULES)}):')
    for rid, desc, where, _ in RULES:
        print(f'  {rid:<14} {where:<8} {desc}')
    print(f'Cleared hits ({sum(s.cleared.values())}):')
    for (rid, f, field, reason), n in sorted(s.cleared.items()):
        print(f'  {rid:<14} {f} [{field}] x{n}: {reason}')
    if a.kb:
        rep = kb_report(a.kb)
        print(f'Tenant-sourced knowledge-base parts ({len(rep)}), none published:')
        for rel, what, why in rep:
            print(f'  {rel}: {what} -> {why}')
    if s.hits:
        print(f'\nUNCLEARED HITS ({len(s.hits)}): tenant data may be published.', file=sys.stderr)
        for rid, f, field, m, ctx in s.hits[:200]:
            print(f'  {rid:<14} {f} [{field or ""}] {m!r}  in {ctx!r}', file=sys.stderr)
        return 1
    print('\nNo uncleared hits: the published files hold catalog metadata only.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
