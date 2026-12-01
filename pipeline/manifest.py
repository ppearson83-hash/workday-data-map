"""Write data/manifest.json: source hashes (files and directories under pipeline/source/), blueprint/ and health check catalogue hashes, export dates, per-output row counts and hashes, pipeline code hash.

Everything in the manifest is a pure function of the repo contents (no timestamps, no git commit),
so rebuilding from the same sources with the pinned packages reproduces it byte for byte.
"""
import hashlib, json, os, sys
import pyarrow as pa, pyarrow.parquet as pq

root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
data = os.path.join(root, 'data')
src = os.path.join(root, 'pipeline', 'source')
CODE = ['pipeline/run.sh', 'pipeline/build.py', 'pipeline/apis.py', 'pipeline/kb.py', 'pipeline/blueprint.py',
        'pipeline/health_checks.py', 'pipeline/to_arrow.py', 'pipeline/manifest.py', 'mcp/build_bundle.py', 'mcp/test/duckdb_counts.py',
        'requirements.lock']

def files_under(d):
    """Relative paths of all files under d, sorted, skipping caches."""
    out = []
    for base, dirs, files in os.walk(d):
        dirs[:] = sorted(x for x in dirs if x != '__pycache__')
        out += [os.path.relpath(os.path.join(base, f), d).replace(os.sep, '/') for f in files]
    return sorted(out)

def tree_sha(d, skip=()):
    h = hashlib.sha256()
    for f in files_under(d):
        if f.startswith(skip): continue
        h.update(f.encode() + b'\0' + sha(os.path.join(d, f)).encode() + b'\0')
    return h.hexdigest()

def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''): h.update(chunk)
    return h.hexdigest()

def arrow_rows(path):
    with pa.OSFile(path, 'rb') as f: return pa.ipc.open_stream(f).read_all().num_rows

meta = json.load(open(os.path.join(src, 'SOURCES.json')))
sources = {}
for name in sorted(os.listdir(src)):
    if name == 'SOURCES.json': continue
    path = os.path.join(src, name)
    if os.path.isdir(path):
        key = name + '/'
        if key not in meta: sys.exit(f'pipeline/source/{key} has no entry in SOURCES.json')
        sources[key] = dict(sha256=tree_sha(path), **meta[key],
                            files={f: sha(os.path.join(path, f)) for f in files_under(path)})
    else:
        if name not in meta: sys.exit(f'pipeline/source/{name} has no entry in SOURCES.json')
        sources[name] = dict(sha256=sha(path), **meta[name])

code = hashlib.sha256()
for p in CODE:
    code.update(p.encode() + b'\0' + open(os.path.join(root, p), 'rb').read() + b'\0')

outputs = {}
for t in sorted(f[:-8] for f in os.listdir(data) if f.endswith('.parquet')):
    pqf, arf = f'{data}/{t}.parquet', f'{data}/{t}.arrow'
    outputs[f'{t}.parquet'] = dict(rows=pq.ParquetFile(pqf).metadata.num_rows, sha256=sha(pqf))
    outputs[f'{t}.arrow'] = dict(rows=arrow_rows(arf), sha256=sha(arf))
outputs['blueprint.json'] = dict(sha256=sha(f'{data}/blueprint.json'))

manifest = dict(
    manifest_version=1,
    export_date=max(s['export_date'] for s in sources.values()),
    sources=sources,
    inputs={'blueprint/': dict(sha256=tree_sha(os.path.join(root, 'blueprint'), skip=('check/',)), note='Markdown and SQL rendered into data/blueprint.json (blueprint/check/ excluded)'),
            'backlog/health/checks.json': dict(sha256=sha(os.path.join(root, 'backlog', 'health', 'checks.json')),
                                               note='Health check catalogue; its tenant-free fields become data/health_checks.parquet (pipeline/health_checks.py)')},
    pipeline=dict(code_sha256=code.hexdigest(), files=CODE,
                  note='Hash of the pipeline code and lock file; find the commit with git log -- pipeline requirements.lock'),
    outputs=outputs,
)
with open(f'{data}/manifest.json', 'w') as f:
    json.dump(manifest, f, indent=2, sort_keys=False); f.write('\n')
print('manifest:', {k: v['rows'] for k, v in outputs.items() if k.endswith('.parquet')})
