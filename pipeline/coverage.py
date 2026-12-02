"""MAP-003: coverage and evidence scorecard per area.

Writes data/coverage.parquet (one row per catalog table) and data/coverage_areas.parquet (one row per area with a
knowledge base: what was and was not read from a live Workday system, the KB file that says so, and the KB
conformance figures from kb/reports/<kb>.json).

A table is a stub when n_columns <= 3: the catalog publishes only id, display id and Workday id for it, so it acts as
a foreign-key target with no business fields. Nothing here recounts KB facts: the per-area statements read the KB
files and kb/reports/<kb>.json that kb.validate (MAP-023) writes.

Usage: python3 pipeline/coverage.py <data dir>
"""
import csv, json, os, sys
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB_MAX_COLUMNS = 3
KB_TABLES = {  # KB -> (table file in the snapshot, table id column, confidence column or None)
    'hr': ('data/hr_tables.csv', 'table', 'confidence'),
    'finance': ('data_model/tables.csv', 'table_id', 'confidence'),
    'psa': ('data_model/tables.csv', 'table_id', None),
}
AREA_KB = {'HR': 'hr', 'Finance': 'finance', 'PSA': 'psa'}
# What each area's knowledge base read from a live Workday system, in the KB's own words, and the file that says so.
# The Finance count comes from the KB's business process rows whose source says they were read from the demo system;
# it is shown separately and never merged into the inferred count.
STATEMENTS = {
    'hr': dict(
        live_read='Nothing. The security read was refused (consent required), so group-to-domain mappings and business '
                  'process step flows are inferred from Workday documentation.',
        evidence_file='kb/snapshot/hr/docs/security-model.md'),
    'finance': dict(
        live_read='Business process definitions (their row count is shown separately above) and security policies '
                  'were read from read-only reports in the demo Workday system. Group lists there are truncated, and '
                  'the read itself is not published.',
        evidence_file='kb/snapshot/finance/README_FOR_AGENTS.md'),
    'psa': dict(
        live_read='Nothing. Most business process step flows and security group assignments are inferred and still '
                  'to be checked against a live system.',
        evidence_file='kb/snapshot/psa/README.md'),
}


def kb_tables(kb):
    path, key, conf = KB_TABLES[kb]
    full = os.path.join(ROOT, 'kb', 'snapshot', kb, path)
    if not os.path.exists(full):
        return None
    with open(full, newline='', encoding='utf-8') as f:
        return {r[key]: (r.get(conf) or None) if conf else None for r in csv.DictReader(f)}


def live_read_rows(kb):
    """Rows the KB says came from a live system read (source starts with 'tenant'), for Finance's process file."""
    p = os.path.join(ROOT, 'kb', 'snapshot', kb, 'business_processes', 'business_processes.csv')
    if not os.path.exists(p):
        return 0
    with open(p, newline='', encoding='utf-8') as f:
        return sum(1 for r in csv.DictReader(f) if str(r.get('source', '')).lower().startswith('tenant'))


def kb_report(kb):
    p = os.path.join(ROOT, 'kb', 'reports', f'{kb}.json')
    if not os.path.exists(p):
        return None
    return json.load(open(p, encoding='utf-8'))


def main(data):
    tables = pd.read_parquet(f'{data}/tables.parquet')
    apis = pd.read_parquet(f'{data}/apis.parquet')
    with_api = {t for ts in apis['tables'] if ts is not None for t in ts}
    kbs = {kb: kb_tables(kb) for kb in KB_TABLES}
    rows = []
    for t in tables.itertuples():
        kb = AREA_KB.get(t.area)
        listed = [k for k, v in kbs.items() if v is not None and t.table_name in v]
        conf = next((kbs[k][t.table_name] for k in ([kb] if kb in listed else listed) if kbs[k][t.table_name]), None)
        rows.append(dict(table_name=t.table_name, area=t.area, subarea=t.subarea, n_columns=int(t.n_columns),
                         is_stub=bool(t.n_columns <= STUB_MAX_COLUMNS), has_api=t.table_name in with_api,
                         in_kb=', '.join(listed) if listed else None, in_own_kb=kb in listed, kb_confidence=conf))
    cov = pd.DataFrame(rows).sort_values('table_name').reset_index(drop=True)
    cov.to_parquet(f'{data}/coverage.parquet', index=False)

    areas = []
    for area, kb in AREA_KB.items():
        rep = kb_report(kb)
        sub = cov[cov.area == area]
        loaded = kbs[kb] is not None and rep is not None
        areas.append(dict(
            area=area, kb=kb, kb_loaded=loaded,
            tables=len(sub), stub_tables=int(sub.is_stub.sum()), api_tables=int(sub.has_api.sum()),
            kb_tables=int(sub.in_own_kb.sum()),  # the area's own KB, matching the conformance figure beside it
            kb_errors=int(rep['summary']['errors']) if rep else None,
            kb_warnings=int(rep['summary']['warnings']) if rep else None,
            live_read=STATEMENTS[kb]['live_read'], evidence_file=STATEMENTS[kb]['evidence_file'],
            live_read_rows=live_read_rows(kb),
            stub_rule=f'n_columns <= {STUB_MAX_COLUMNS}'))
    pd.DataFrame(areas).to_parquet(f'{data}/coverage_areas.parquet', index=False)
    print('coverage:', len(cov), 'tables;', {a['area']: (a['stub_tables'], a['live_read_rows']) for a in areas})


if __name__ == '__main__':
    main(sys.argv[1])
