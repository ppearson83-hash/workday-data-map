"""Invariants of the built data map (see LESSONS.md). Run: python -m pytest

Expected counts are for the 2026-12-01 exports. When a new Workday release changes them,
update the constants here in the same commit as the new source files, so the change is reviewed.
"""
import csv, hashlib, json, os, subprocess
import duckdb, pyarrow as pa, pyarrow.parquet as pq, openpyxl
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DATA = os.path.join(ROOT, 'data')
SRC = os.path.join(ROOT, 'pipeline', 'source')
# SEC-035: the raw exports are private. Their tests run where they are available (PIPELINE_SOURCE_DIR, e.g. the
# private project store); CI checks every later stage from the committed outputs.
RAW = os.environ.get('PIPELINE_SOURCE_DIR') or os.path.join(ROOT, 'no-raw-exports')
SOURCES = json.load(open(os.path.join(SRC, 'SOURCES.json')))
needs_raw = pytest.mark.skipif(not all(os.path.isfile(os.path.join(RAW, n)) for n in SOURCES),
                               reason='raw Workday exports are private (SEC-035); set PIPELINE_SOURCE_DIR to run')
CORE_OUTPUTS = ['tables', 'columns', 'relationships', 'domains', 'apis']
# Every Parquet in data/ (core map + knowledge-base outputs such as processes, security_groups).
OUTPUTS = sorted(f[:-8] for f in os.listdir(DATA) if f.endswith('.parquet'))

EXPECTED_TABLES = 1250
EXPECTED_COLUMNS = 19331
# The Workday MCP catalogue has 4,571 tools. The source CSV leaves out these segments (1,209 tools).
CATALOGUE_TOOLS = 4571
EXCLUDED_SEGMENTS = {
    'Core Implementation Service': 655, 'Student Records': 160, 'Academic Foundation': 77,
    'Student Finance': 63, 'Student Core': 60, 'Financial Aid': 58, 'Admissions': 46,
    'Academic Advising': 37, 'Student Recruiting': 33, 'Campus Engagement': 8,
    'Student Transfer Credit': 8, 'Action Items and Holds': 3, 'Student Financials': 1,
}
EXPECTED_OPERATIONS = CATALOGUE_TOOLS - sum(EXCLUDED_SEGMENTS.values())  # 3,362
CATALOG_HEADERS = ['Catalog', 'Schema', 'Table', 'Business Object for Table', 'Table Domain(s)', 'Column',
    'Fully Qualified Column Identifier', 'Field for Column', 'Data Type', 'Field Description',
    'Column Domain(s)', 'Key', 'Reference Table(s)', 'Eligible for Materialization in Data Lake',
    'Opted in for Data Lake']


def q(sql):
    con = duckdb.connect()
    con.execute(f"set file_search_path='{DATA}'")
    return con.execute(sql).fetchall()

def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()

@pytest.fixture(scope='module')
def manifest():
    path = os.path.join(DATA, 'manifest.json')
    assert os.path.exists(path), 'data/manifest.json is missing; run pipeline/run.sh'
    return json.load(open(path))


# --- source exports -------------------------------------------------------

@needs_raw
def test_catalog_headers_on_row_3():
    ws = openpyxl.load_workbook(os.path.join(RAW, 'workday_core_catalog.xlsx')).worksheets[0]  # not read_only: it misreports this file's size
    row3 = next(ws.iter_rows(min_row=3, max_row=3, values_only=True))
    assert [c for c in row3 if c is not None] == CATALOG_HEADERS, f'catalog header row 3 changed: {row3}'

@needs_raw
def test_source_operations_count():
    with open(os.path.join(RAW, 'workday_api_operations.csv'), newline='') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == EXPECTED_OPERATIONS, (
        f'workday_api_operations.csv has {len(rows)} operations, expected {EXPECTED_OPERATIONS}')
    leaked = sorted({r['segment'] for r in rows} & EXCLUDED_SEGMENTS.keys())
    assert not leaked, f'excluded segments present in source: {leaked}'

@needs_raw
def test_raw_exports_match_their_recorded_hashes():
    for n, m in SOURCES.items():
        assert sha(os.path.join(RAW, n)) == m['sha256'], f'{n} is not the export SOURCES.json records'

def test_operations_count_from_the_built_map():
    # The same counts as the raw list, checked on what is published (data/apis.parquet is one row per operation).
    t = pq.read_table(os.path.join(DATA, 'apis.parquet'), columns=['name', 'segment'])
    names, segments = t.column('name').to_pylist(), set(t.column('segment').to_pylist())
    assert len(names) == len(set(names)) == EXPECTED_OPERATIONS
    assert not (segments & EXCLUDED_SEGMENTS.keys()), f'excluded segments in data/apis.parquet: {segments & EXCLUDED_SEGMENTS.keys()}'

def norm_text_sha(path):
    """sha256 of a text file with CRLF folded to LF and trailing newlines dropped (SOURCES.json text_sha256)."""
    data = open(path, 'rb').read().replace(b'\r\n', b'\n').rstrip(b'\n')
    return hashlib.sha256(data).hexdigest()


def test_no_raw_export_is_committed():
    # SEC-035: only SOURCES.json is tracked under pipeline/source/, and no tracked file anywhere is a raw export
    # (by name, by spreadsheet type, or by content hash, so a renamed copy is caught too).
    tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True).stdout.decode().split('\0')
    tracked = [t for t in tracked if t]
    under = [t for t in tracked if t.startswith('pipeline/source/') and t != 'pipeline/source/SOURCES.json']
    assert not under, f'raw exports are private (SEC-035); remove from git: {under}'
    stems = {os.path.splitext(n)[0].lower() for n in SOURCES}
    named = [t for t in tracked if os.path.basename(t).lower().split('.')[0] in stems
             or t.lower().endswith(('.xlsx', '.xls', '.xlsm', '.xlsb', '.ods'))]
    assert not named, f'raw export or spreadsheet committed: {named}'
    # Content, not name: an exact copy (any name), or a text copy re-saved with other line endings or a trailing newline.
    sizes = {m['bytes'] for m in SOURCES.values()}
    hashes = {m['sha256'] for m in SOURCES.values()}
    text_hashes = {m['text_sha256'] for m in SOURCES.values() if m.get('text_sha256')}
    copies = []
    for t in tracked:
        p = os.path.join(ROOT, t)
        if not os.path.isfile(p):
            continue
        size = os.path.getsize(p)
        if size in sizes and sha(p) in hashes:
            copies.append(t)
        elif text_hashes and t.lower().endswith(('.csv', '.tsv', '.txt')) and size > 50_000 and norm_text_sha(p) in text_hashes:
            copies.append(t)
    assert not copies, f'a raw export is committed under another name: {copies}'


# --- built data -----------------------------------------------------------

def test_1250_tables():
    n = q("select count(*) from 'tables.parquet'")[0][0]
    assert n == EXPECTED_TABLES, f'tables.parquet has {n} tables, expected {EXPECTED_TABLES}'
    d = q("select count(distinct table_name) from 'tables.parquet'")[0][0]
    assert d == n, f'tables.parquet has {n - d} duplicate table names'

def test_column_count():
    n = q("select count(*) from 'columns.parquet'")[0][0]
    assert n == EXPECTED_COLUMNS, f'columns.parquet has {n} columns, expected {EXPECTED_COLUMNS}'

def test_exactly_one_pk_per_table():
    bad = q("""select t.table_name, count(c.column_name) filter (where c.key = 'PK') as pks
               from 'tables.parquet' t left join 'columns.parquet' c using (table_name)
               group by all having pks <> 1 order by 1""")
    assert not bad, f'{len(bad)} tables do not have exactly one PK, e.g. {bad[:5]}'
    bad_pk = q("select count(*) from 'tables.parquet' where pk is null or pk = '' or pk like '%,%'")[0][0]
    assert bad_pk == 0, f'{bad_pk} rows in tables.parquet have an empty or multi-column pk'

def test_operation_count_reconciles_to_4571_catalogue():
    n = q("select count(*) from 'apis.parquet'")[0][0]
    assert n == EXPECTED_OPERATIONS, (
        f'apis.parquet has {n} operations, expected {EXPECTED_OPERATIONS} '
        f'({CATALOGUE_TOOLS} catalogue tools minus {sum(EXCLUDED_SEGMENTS.values())} in excluded segments)')
    d = q("select count(distinct name) from 'apis.parquet'")[0][0]
    assert d == n, f'apis.parquet has {n - d} duplicate operation names'

def test_every_relationship_from_table_exists():
    bad = q("""select distinct from_table from 'relationships.parquet'
               where from_table not in (select table_name from 'tables.parquet') order by 1""")
    assert not bad, f'{len(bad)} relationships.from_table values are not in tables.parquet: {bad[:5]}'

def test_every_relationship_to_table_exists():
    bad = q("""select distinct to_table from 'relationships.parquet'
               where to_table not in (select table_name from 'tables.parquet') order by 1""")
    assert not bad, f'{len(bad)} relationships.to_table values are not in tables.parquet: {bad[:5]}'

def test_api_table_matches_exist():
    bad = q("""select distinct t from (select unnest(tables) as t from 'apis.parquet')
               where t not in (select table_name from 'tables.parquet')""")
    assert not bad, f'apis.parquet maps operations to unknown tables: {bad[:5]}'

@pytest.mark.parametrize('name', OUTPUTS)
def test_parquet_and_arrow_row_counts_equal(name):
    p = pq.ParquetFile(os.path.join(DATA, f'{name}.parquet')).metadata.num_rows
    with pa.OSFile(os.path.join(DATA, f'{name}.arrow'), 'rb') as f:
        reader = pa.ipc.open_stream(f)
        a = reader.read_all().num_rows
    assert p == a, f'{name}: parquet has {p} rows, arrow has {a}'

@pytest.mark.parametrize('name', OUTPUTS)
def test_arrow_is_uncompressed_copy_of_parquet(name):
    p = pq.read_table(os.path.join(DATA, f'{name}.parquet'))
    with pa.OSFile(os.path.join(DATA, f'{name}.arrow'), 'rb') as f:
        a = pa.ipc.open_stream(f).read_all()
    assert a.equals(p), f'{name}.arrow content differs from {name}.parquet'


# --- manifest -------------------------------------------------------------

def files_under(d):
    out = []
    for base, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if x != '__pycache__']
        out += [os.path.relpath(os.path.join(base, f), d).replace(os.sep, '/') for f in files]
    return sorted(out)

def test_core_outputs_present():
    missing = [o for o in CORE_OUTPUTS if o not in OUTPUTS]
    assert not missing, f'data/ is missing {missing}'

def test_manifest_source_hashes(manifest):
    # The manifest carries the recorded hashes of the private exports (SEC-035), exactly as SOURCES.json has them.
    assert sorted(manifest['sources']) == sorted(SOURCES), f'manifest sources {sorted(manifest["sources"])} != SOURCES.json {sorted(SOURCES)}'
    for n, m in SOURCES.items():
        entry = manifest['sources'][n]
        assert entry.get('export_date') and entry['sha256'] == m['sha256'] and entry['bytes'] == m['bytes'], (
            f'pipeline/source/SOURCES.json changed for {n} since data/manifest.json was written; rerun pipeline/run.sh')
        assert all(b.startswith('data/') for b in entry['builds'])

def test_manifest_blueprint_inputs(manifest):
    # AI-042: one entry per part of blueprint/ (check/ excluded), so pull requests that change different parts merge cleanly.
    d = os.path.join(ROOT, 'blueprint')
    want = {}
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if name in ('check', '__pycache__'): continue
        if os.path.isdir(p):
            h = hashlib.sha256()
            for f in files_under(p):
                h.update(f.encode() + b'\0' + sha(os.path.join(p, f)).encode() + b'\0')
            want[f'blueprint/{name}/'] = h.hexdigest()
        else:
            want[f'blueprint/{name}'] = sha(p)
    got = {k: v['sha256'] for k, v in manifest['inputs'].items() if k.startswith('blueprint/')}
    assert got == want, (f'blueprint/ changed since data/blueprint/ was built: {sorted(k for k in set(got) | set(want) if got.get(k) != want.get(k))}; '
                         'rerun pipeline/run.sh')

def test_blueprint_panes_one_file_each():
    panes = sorted(f for f in os.listdir(os.path.join(DATA, 'blueprint')))
    assert panes == ['core.json', 'finance.json', 'hr.json', 'overview.json', 'psa.json'], panes
    assert not os.path.exists(os.path.join(DATA, 'blueprint.json')), 'data/blueprint.json is the pre-AI-042 form; rerun pipeline/run.sh'

def test_manifest_lists_exactly_the_data_files(manifest):
    on_disk = sorted([f for f in os.listdir(DATA) if f not in ('manifest.json', 'blueprint')]
                     + [f'blueprint/{f}' for f in os.listdir(os.path.join(DATA, 'blueprint'))])
    assert sorted(manifest['outputs']) == on_disk, (
        f'data/ and manifest outputs differ: {sorted(set(on_disk) ^ set(manifest["outputs"]))}; rerun pipeline/run.sh')

@pytest.mark.parametrize('name', [f'{o}.{ext}' for o in OUTPUTS for ext in ('parquet', 'arrow')] + [f'blueprint/{k}.json' for k in ('overview', 'core', 'hr', 'finance', 'psa')])
def test_manifest_matches_output(manifest, name):
    entry = manifest['outputs'].get(name)
    assert entry, f'data/manifest.json has no entry for {name}'
    assert entry['sha256'] == sha(os.path.join(DATA, name)), (
        f'data/{name} changed without data/manifest.json; rerun pipeline/run.sh and commit both')
    if name.endswith('.parquet'):
        n = q(f"select count(*) from '{name}'")[0][0]
        assert entry['rows'] == n, f'manifest says {name} has {entry["rows"]} rows, DuckDB counts {n}'

def test_manifest_pipeline_code_hash(manifest):
    h = hashlib.sha256()
    for p in manifest['pipeline']['files']:
        h.update(p.encode() + b'\0' + open(os.path.join(ROOT, p), 'rb').read() + b'\0')
    assert manifest['pipeline']['code_sha256'] == h.hexdigest(), (
        'pipeline code or requirements.lock changed since data/ was built; rerun pipeline/run.sh')


# --- environment ----------------------------------------------------------

def test_lock_file_pins_exact_versions():
    # SEC-018: each entry is 'name==version \\' followed by its '--hash=sha256:' lines
    lines = [l.strip() for l in open(os.path.join(ROOT, 'requirements.lock')) if l.strip() and not l.startswith('#')]
    pins = [l.rstrip('\\').strip() for l in lines if not l.startswith('--hash=')]
    loose = [l for l in pins if '==' not in l or any(c in l for c in '<>~*')]
    assert pins and not loose, f'requirements.lock has unpinned entries: {loose}'
    assert len([l for l in lines if l.startswith('--hash=sha256:')]) >= len(pins), 'requirements.lock is missing --hash lines'


def test_bundle_domain_groups_are_single_groups():
    """MAP-017: PSA multi-value cells moved from '; ' to ' | '; a reader splitting on the
    old separator would turn a list of groups into one fake group name."""
    import gzip, json
    from pathlib import Path
    b = json.load(gzip.open(Path(__file__).resolve().parent.parent / "mcp" / "data" / "map.json.gz"))
    assert not [d["group"] for d in b["domain_groups"] if "|" in d["group"] or ";" in d["group"]]
