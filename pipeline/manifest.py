"""Write data/manifest.json: the raw export hashes recorded in pipeline/source/SOURCES.json (the exports are private, SEC-035), the knowledge base
snapshot hashes (kb/snapshot/, via kb.snapshot), blueprint/ and health check catalogue hashes, export dates, per-output row counts and hashes, pipeline code hash.

Everything in the manifest is a pure function of the repo contents (no timestamps, no git commit),
so rebuilding from the same sources with the pinned packages reproduces it byte for byte.
"""
import hashlib, json, os, sys
import pyarrow as pa, pyarrow.parquet as pq

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from kb import snapshot  # noqa: E402

root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
data = os.path.join(root, 'data')
src = os.path.join(root, 'pipeline', 'source')
CODE = ['pipeline/run.sh', 'pipeline/sources.py', 'pipeline/source/SOURCES.json', 'pipeline/build.py', 'pipeline/apis.py', 'pipeline/op_table_map.py', 'pipeline/processes.py', 'pipeline/process_model.py', 'pipeline/targets.py', 'pipeline/task_cards.py', 'pipeline/manager_tasks.json', 'pipeline/worker_topics.py', 'pipeline/worker_topics.json', 'pipeline/blueprint.py',
        'pipeline/health_checks.py', 'pipeline/health_govern.py', 'pipeline/coverage.py', 'pipeline/checks.py', 'pipeline/api_fields.py', 'pipeline/migration_coverage.py', 'pipeline/extraction_plan.py', 'pipeline/extraction_prefer.json', 'blueprint/finance/migration_map.csv', 'blueprint/hr/migration_map.csv', 'pipeline/security_crosswalk.py', 'security/sensitivity/domain_classes.csv', 'security/sod/build_matrix.py', 'assessment/packs/controls.json', 'kb/library/assessment/checks.csv', 'kb/library/assessment/setup_objects.csv', 'kb/libraries.py', 'kb/keys.py', 'pipeline/to_arrow.py', 'pipeline/manifest.py', 'mcp/build_bundle.py', 'mcp/test/duckdb_counts.py', 'kb/snapshot.py', 'vendor/duckdb/manifest.json',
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

def blueprint_inputs():
    """AI-042: one hash per part of blueprint/ (README.md, core/, hr/, finance/, psa/; check/ excluded), each its own
    entry, so pull requests that change different parts change different lines of this file and merge cleanly."""
    d = os.path.join(root, 'blueprint')
    out = {}
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if name in BLUEPRINT_SKIP: continue
        if os.path.isdir(p):
            pane = f'data/blueprint/{name}.json' if os.path.exists(os.path.join(root, 'data', 'blueprint', f'{name}.json')) else 'no pane of its own'
            out[f'blueprint/{name}/'] = dict(sha256=tree_sha(p), note=f'Rendered into {pane} (pipeline/blueprint.py)')
        else:
            out[f'blueprint/{name}'] = dict(sha256=sha(p), note='Rendered into data/blueprint/overview.json (pipeline/blueprint.py)')
    return out

BLUEPRINT_SKIP = ('check', '__pycache__')  # blueprint/check/ is generated from the schemas, not rendered

def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''): h.update(chunk)
    return h.hexdigest()

def arrow_rows(path):
    with pa.OSFile(path, 'rb') as f: return pa.ipc.open_stream(f).read_all().num_rows

# SEC-035: the raw exports are private; SOURCES.json records their hashes, and the manifest carries them as recorded.
# Anything else under pipeline/source/ is refused, so an export cannot come back into the repository unnoticed.
meta = json.load(open(os.path.join(src, 'SOURCES.json')))
sys.path.insert(0, os.path.join(root, 'pipeline'))
import sources as _sources
_sources.require_clean()
sources = {name: dict(sha256=m['sha256'], bytes=m['bytes'], description=m['description'], export_date=m['export_date'],
                      builds=m['builds'], location='private project store (not in the repository, SEC-035)')
           for name, m in sorted(meta.items())}

# The same three hashes go into the MCP bundle (mcp/data/map.json.gz meta.kb_snapshots).
hl = snapshot.hash_list()
knowledge_bases = {}
for kb in snapshot.KBS:
    m = snapshot.manifest(kb)
    knowledge_bases[kb] = dict(sha256=snapshot.snapshot_sha(kb), path=f'kb/snapshot/{kb}/',
                               manifest_sha256=snapshot.sha256(snapshot.manifest_path(kb)),
                               files=len(m['files']), contract_version=m['contract_version'])
    if hl.get(kb, {}).get('snapshot_sha256') != knowledge_bases[kb]['sha256']:
        sys.exit(f'kb/snapshot/{kb}/ does not match kb/snapshot/SNAPSHOT.json; run python3 -m kb.refresh or fix the snapshot')

code = hashlib.sha256()
for p in CODE:
    code.update(p.encode() + b'\0' + open(os.path.join(root, p), 'rb').read() + b'\0')

outputs = {}
for t in sorted(f[:-8] for f in os.listdir(data) if f.endswith('.parquet')):
    pqf, arf = f'{data}/{t}.parquet', f'{data}/{t}.arrow'
    outputs[f'{t}.parquet'] = dict(rows=pq.ParquetFile(pqf).metadata.num_rows, sha256=sha(pqf))
    outputs[f'{t}.arrow'] = dict(rows=arrow_rows(arf), sha256=sha(arf))
for f in sorted(os.listdir(f'{data}/blueprint')):  # AI-042: one rendered pane per file
    outputs[f'blueprint/{f}'] = dict(sha256=sha(f'{data}/blueprint/{f}'))
outputs['process_model.json'] = dict(sha256=sha(f'{data}/process_model.json'))
outputs['task_cards.json'] = dict(sha256=sha(f'{data}/task_cards.json'))
outputs['worker_topics.json'] = dict(sha256=sha(f'{data}/worker_topics.json'))

# MAP-010: the DuckDB-WASM build the explorer reads these files with, pinned in vendor/duckdb-build/package.json.
runtime = dict(duckdb_wasm=json.load(open(os.path.join(root, 'vendor', 'duckdb', 'manifest.json')))['version'],
               note='Self-hosted under vendor/duckdb/ (vendor/duckdb-build); the explorer reads data/*.arrow with it')
manifest = dict(
    manifest_version=1,
    export_date=max(s['export_date'] for s in sources.values()),
    sources=sources,
    knowledge_bases=knowledge_bases,
    inputs={**blueprint_inputs(),
            'api_fields/': dict(sha256=tree_sha(os.path.join(root, 'api_fields'), skip=('capture.py',)),
                                note='Operation list and HR/PSA fields read from Workday published service schemas; become data/api_fields.parquet (pipeline/api_fields.py)'),
            'backlog/health/checks.json': dict(sha256=sha(os.path.join(root, 'backlog', 'health', 'checks.json')),
                                               note='Health check catalogue; its tenant-free fields become data/health_checks.parquet (pipeline/health_checks.py)')},
    pipeline=dict(code_sha256=code.hexdigest(), files=CODE,
                  note='Hash of the pipeline code and lock file; find the commit with git log -- pipeline requirements.lock'),
    runtime=runtime,
    outputs=outputs,
)
with open(f'{data}/manifest.json', 'w') as f:
    json.dump(manifest, f, indent=2, sort_keys=False); f.write('\n')
print('manifest:', {k: v['rows'] for k, v in outputs.items() if k.endswith('.parquet')})
