"""The map version an engine build was made from (INT-012).

Every mapping.yaml, FDD and TDD records the same map_version the MCP server reports (mcp/data/map.json.gz meta)
plus the data/manifest.json hashes of the parquet files the engine read, so a catalog refresh shows up as a
diff in the committed example outputs instead of silently making a delivered integration stale."""
import functools, gzip, hashlib, json, os
from .catalog import DATA, REPO

BUNDLE = os.path.join(REPO, 'mcp', 'data', 'map.json.gz')
READS = ('columns.parquet', 'tables.parquet', 'apis.parquet', 'domains.parquet')   # what ie/catalog.py opens


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


@functools.lru_cache(maxsize=1)
def pin():
    manifest_path = os.path.join(DATA, 'manifest.json')
    manifest = json.load(open(manifest_path))
    with gzip.open(BUNDLE) as f:
        meta = json.load(f)['meta']
    # Only the entries for the files the engine reads: hashing the whole manifest would mark the examples stale on
    # every unrelated data/ change (for example a new tenant-health output).
    files, stale = {}, []
    for name in READS:
        want = manifest['outputs'][name]['sha256']
        files[name] = want
        if sha256(os.path.join(DATA, name)) != want:
            stale.append(name)
    return {
        'map_version': meta['map_version'],
        'built_at': meta['built_at'],
        'data_files_sha256': files,
        # Files on disk that differ from data/manifest.json. Must be empty; tests/test_examples.py fails otherwise.
        'data_files_not_matching_manifest': stale,
    }
