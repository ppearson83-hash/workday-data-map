"""Write data/manifest.json: source hashes, export dates, per-output row counts and hashes, pipeline code hash.

Everything in the manifest is a pure function of the repo contents (no timestamps, no git commit),
so rebuilding from the same sources with the pinned packages reproduces it byte for byte.
"""
import hashlib, json, os, sys
import pyarrow as pa, pyarrow.parquet as pq

root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
data = os.path.join(root, 'data')
src = os.path.join(root, 'pipeline', 'source')
OUTPUTS = ['tables', 'columns', 'relationships', 'domains', 'apis']
CODE = ['pipeline/run.sh', 'pipeline/build.py', 'pipeline/apis.py', 'pipeline/to_arrow.py', 'pipeline/manifest.py', 'requirements.lock']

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
    if name not in meta: sys.exit(f'pipeline/source/{name} has no entry in SOURCES.json')
    sources[name] = dict(sha256=sha(os.path.join(src, name)), **meta[name])

code = hashlib.sha256()
for p in CODE:
    code.update(p.encode() + b'\0' + open(os.path.join(root, p), 'rb').read() + b'\0')

outputs = {}
for t in OUTPUTS:
    pqf, arf = f'{data}/{t}.parquet', f'{data}/{t}.arrow'
    outputs[f'{t}.parquet'] = dict(rows=pq.ParquetFile(pqf).metadata.num_rows, sha256=sha(pqf))
    outputs[f'{t}.arrow'] = dict(rows=arrow_rows(arf), sha256=sha(arf))

manifest = dict(
    manifest_version=1,
    export_date=max(s['export_date'] for s in sources.values()),
    sources=sources,
    pipeline=dict(code_sha256=code.hexdigest(), files=CODE,
                  note='Hash of the pipeline code and lock file; find the commit with git log -- pipeline requirements.lock'),
    outputs=outputs,
)
with open(f'{data}/manifest.json', 'w') as f:
    json.dump(manifest, f, indent=2, sort_keys=False); f.write('\n')
print('manifest:', {k: v['rows'] for k, v in outputs.items() if k.endswith('.parquet')})
