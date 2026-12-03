"""Operation -> table links, scored and sourced (MAP-005).

    python pipeline/op_table_map.py data

Reads data/apis.parquet (one row per catalog operation, with the name-match candidate pipeline/apis.py found),
data/tables.parquet and the knowledge base snapshot (kb/snapshot/), and writes:

  data/op_table_map.parquet  one row per operation -> table link and origin:
      name (catalog operation, the key of data/apis.parquet), kb_op_id (the knowledge base's own op_id, when a
      knowledge base gave the link), segment, area, table_name, access (read|write),
      kb (psa | finance | hr | catalog), match_method, score (0..1), source, confidence
  data/op_unmapped.parquet   the worklist: every in-scope operation with no link, with the reason

and rewrites the tables / table_match / source / confidence columns (plus the MAP-035 impl_tooling and
loader_only flags from api_fields/impl_flags.csv) of data/apis.parquet from the map, so the
explorer, the MCP bundle and the coverage scorecard all read the same links.

Order of evidence. An operation that a knowledge base links keeps only its knowledge base links; the name match
is the fallback for operations no knowledge base covers.

  kb_psa       psa-kb/apis/op_table_map.csv. Source and confidence are the operation's own row in
               psa-kb/apis/operations.csv (public_api_directory), access as the KB states it.
  kb_finance   finance-kb/apis/op_table_map.csv. Its source text is 'public_api_directory+inferred', which
               kb.provenance tags public_api_directory at medium confidence.
  kb_hr_bp     hr-kb/data/bp_op_links.csv rows whose status is exact_* (the operation named in the process's own
               documentation, found in the API directory). The HR KB has no direct operation -> table map, so the
               operation inherits the tables its process reads or writes (hr-kb crosswalk, facet 'data'), with
               that row's access. Source workday_docs (the process documentation names both), confidence medium.
  name_exact   the whole object of the operation name is a table name (pipeline/apis.py match): inferred, medium.
  name_partial only noise words were dropped from the object to find a table (see name_match): inferred, low.
               Other candidates go to the worklist as 'weak_name_match' so a person can confirm them.

score: 1.0 for a knowledge base link and a whole-object name match; for a partial match, the share of the
object's words the table name keeps. The measured precision of the inferred links is in
pipeline/review/op_table_inferred_sample.csv (hand-checked) and pipeline/README_op_table_map.md.
"""
import csv
import os
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from kb import keys, provenance  # noqa: E402
sys.path.insert(0, str(REPO / 'pipeline'))
from apis import VERBS, singular  # noqa: E402

SNAP = REPO / 'kb' / 'snapshot'
COLS = ['name', 'kb_op_id', 'segment', 'area', 'table_name', 'access', 'kb', 'match_method', 'score', 'source', 'confidence']
UNMAPPED_COLS = ['name', 'segment', 'area', 'verb', 'object', 'read_only', 'reason', 'candidate_table', 'candidate_score']
REASON_TEXT = {
    'no_table_name': 'No table name appears in the operation name, and no knowledge base links it.',
    'weak_name_match': 'Only a weak name match (a table name keeping under half of the operation\'s object words); confirm or reject.',
}


# Words an operation name carries around its object that do not change which table it acts on.
LEAD_NOISE = set(VERBS) | {'common', 'freeze', 'basic', 'bulk', 'configurable'}
TRAIL_NOISE = {'without', 'dependencies', 'event', 'events', 'entry', 'entries', 'data', 'additional', 'submit',
               'old', 'details'}


def name_match(obj, tables):
    """((table, score), None) for the longest run of the object's words that names a table and drops only noise
    words; else (None, (table, score)) for the longest run that names a table at all (a weak candidate), else
    (None, None). score = words kept / object words.

    A run may drop leading words when the table name keeps two or more words ('staffing supervisory
    organization' -> supervisory_organization) or when the dropped words are LEAD_NOISE ('basic gift' -> gift); it may drop trailing words only when they are TRAIL_NOISE. Child objects
    ('journey categories' -> journey, 'veteran status' -> status) are what the hand-checked sample showed the old
    longest-prefix match got wrong, so they go to the worklist instead."""
    n = len(obj)
    if not n:
        return None, None
    weak = None
    for length in range(n, 0, -1):
        for i in range(0, n - length + 1):
            j = i + length
            words = obj[i:j]
            t = next((c for c in ('_'.join(words), '_'.join(words[:-1] + [singular(words[-1])])) if c in tables), None)
            if not t:
                continue
            score = round(length / n, 2)
            lead, trail = obj[:i], obj[j:]
            ok_lead = not lead or length >= 2 or all(w in LEAD_NOISE for w in lead)
            ok_trail = all(w in TRAIL_NOISE for w in trail)
            if ok_lead and ok_trail:
                return (t, 1.0 if not lead and not trail else score), None
            weak = weak or (t, score)
    return None, weak


def read_csv(p):
    with open(p, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def main(out):
    out = Path(out)
    apis = pd.read_parquet(out / 'apis.parquet')
    tables = set(pd.read_parquet(out / 'tables.parquet', columns=['table_name']).table_name)
    res = keys.Resolver(data_dir=out)

    read_only = set(apis[apis.read_only].name)

    def cat_name(op_id):
        return res.ops.get(res.op_key(op_id)) if '.' in op_id else None

    links = []   # dicts in COLS order (name filled in later fields)

    def add(op_id, table, access, kb, method, score, source, confidence):
        name = cat_name(op_id)
        if name is None or table not in tables:
            return
        links.append(dict(name=name, kb_op_id=op_id, table_name=table, access=access, kb=kb, match_method=method, score=score,
                          source=source, confidence=confidence))

    # psa-kb: op -> table with access; provenance from the operation's own row
    psa_ops = {r['op_id']: r for r in read_csv(SNAP / 'psa' / 'apis' / 'operations.csv')}
    for r in read_csv(SNAP / 'psa' / 'apis' / 'op_table_map.csv'):
        o = psa_ops.get(r['op_id'], {})
        src = provenance.source_of(o.get('source'), default='public_api_directory')
        add(r['op_id'], r['table_id'], r['access'], 'psa', 'kb_psa', 1.0, src,
            provenance.confidence_of(src, o.get('source', ''), o.get('confidence')))

    # finance-kb: op -> table with access and its own source text
    for r in read_csv(SNAP / 'finance' / 'apis' / 'op_table_map.csv'):
        src = provenance.source_of(r.get('source'))
        add(r['op_id'], r['table_id'], r['access'], 'finance', 'kb_finance', 1.0, src,
            provenance.confidence_of(src, r.get('source', '')))

    # hr-kb: exact process -> operation links, then the process's tables and access
    bp_tables = {}
    for r in read_csv(SNAP / 'hr' / 'data' / 'crosswalk.csv'):
        if r['facet'] == 'data' and r['table'] and r['action'] in ('read', 'write'):
            bp_tables.setdefault(r['bp_id'], {})
            # a table the process both reads and writes is a write
            if bp_tables[r['bp_id']].get(r['table']) != 'write':
                bp_tables[r['bp_id']][r['table']] = r['action']
    for r in read_csv(SNAP / 'hr' / 'data' / 'bp_op_links.csv'):
        if not r['status'].startswith('exact') or not r['op_id']:
            continue
        for t, acc in sorted(bp_tables.get(r['bp_id'], {}).items()):
            # the process's access, capped at read for a read-only operation (a Get never writes)
            name = cat_name(r['op_id'])
            if name in read_only:
                acc = 'read'
            add(r['op_id'], t, acc, 'hr', 'kb_hr_bp', 1.0, 'workday_docs', 'medium')

    kb_links = pd.DataFrame(links, columns=[c for c in COLS if c not in ('segment', 'area')])
    # an HR operation reached through two processes keeps one row per table (write wins over read); the PSA and
    # Finance rows keep exactly the access their knowledge base states
    kb_links = kb_links.drop_duplicates(['name', 'table_name', 'access', 'kb'])
    hr_rw = (kb_links.kb == 'hr') & kb_links.duplicated(['name', 'table_name', 'kb'], keep=False) & (kb_links.access == 'read')
    kb_links = kb_links[~hr_rw]
    kb_named = set(kb_links.name)

    # name-match fallback for operations no knowledge base links
    name_rows, unmapped = [], []
    for r in apis.itertuples():
        if r.name in kb_named:
            continue
        obj = r.object.split()
        access = 'read' if r.read_only else 'write'
        hit, weak = name_match(obj, tables)
        if hit:
            t, score = hit
            exact = score == 1.0
            name_rows.append(dict(name=r.name, table_name=t, access=access, kb='catalog',
                                  match_method='name_exact' if exact else 'name_partial', score=score,
                                  source='inferred', confidence='medium' if exact else 'low'))
            continue
        unmapped.append(dict(name=r.name, verb=r.verb, object=r.object, read_only=bool(r.read_only),
                             reason='weak_name_match' if weak else 'no_table_name',
                             candidate_table=weak[0] if weak else None, candidate_score=weak[1] if weak else None))

    M = pd.concat([kb_links, pd.DataFrame(name_rows)], ignore_index=True)
    meta = apis.set_index('name')
    M['segment'] = M.name.map(meta.segment)
    M['area'] = M.name.map(meta.area)
    M['score'] = M.score.astype(float)
    M = M[COLS].sort_values(['name', 'table_name', 'kb', 'access']).reset_index(drop=True)
    U = pd.DataFrame(unmapped)
    U['segment'] = U.name.map(meta.segment)
    U['area'] = U.name.map(meta.area)
    U = U[UNMAPPED_COLS].sort_values(['segment', 'name']).reset_index(drop=True)

    assert not set(M.name) & set(U.name), 'an operation is both mapped and on the worklist'
    assert set(M.name) | set(U.name) == set(apis.name), 'an operation is neither mapped nor on the worklist'
    for col, allowed in (('source', provenance.SOURCES), ('confidence', provenance.CONFIDENCES)):
        assert M[col].isin(allowed).all(), f'op_table_map: {col} outside {allowed}'

    M.to_parquet(out / 'op_table_map.parquet', index=False, compression='zstd')
    U.to_parquet(out / 'op_unmapped.parquet', index=False, compression='zstd')

    # apis.parquet carries the same links: distinct tables, the strongest method and provenance per operation
    method_rank = {m: i for i, m in enumerate(('kb_psa', 'kb_finance', 'kb_hr_bp', 'name_exact', 'name_partial'))}
    agg = {}
    for r in M.itertuples():
        a = agg.setdefault(r.name, dict(tables=set(), method=None, prov=[]))
        a['tables'].add(r.table_name)
        if a['method'] is None or method_rank[r.match_method] < method_rank[a['method']]:
            a['method'] = r.match_method
        a['prov'].append((r.source, r.confidence))
    A = apis.copy()
    A['tables'] = [sorted(agg[n]['tables']) if n in agg else [] for n in A.name]
    A['table_match'] = [agg[n]['method'] if n in agg else 'none' for n in A.name]
    best = {n: provenance.best(a['prov']) for n, a in agg.items()}
    A['source'] = [best[n][0] if n in best else 'inferred' for n in A.name]
    A['confidence'] = [best[n][1] if n in best else 'low' for n in A.name]
    # MAP-035: two yes/no flags from the private implementation catalogue (api_fields/impl_flags.py writes the
    # names-only list and records the source by hash): named by Workday's implementation tooling, and loader-only object
    flags = {r['name']: r for r in csv.DictReader(open(os.path.join(REPO, 'api_fields', 'impl_flags.csv')))}
    A['impl_tooling'] = [flags.get(n, {}).get('impl_tooling') == 'true' for n in A.name]
    A['loader_only'] = [flags.get(n, {}).get('loader_only') == 'true' for n in A.name]
    A.to_parquet(out / 'apis.parquet', index=False, compression='zstd')

    print(f'op_table_map: {len(M)} links over {M.name.nunique()} operations; worklist {len(U)}; '
          f'{len(apis)} operations in scope')
    print(M.groupby(['match_method', 'source', 'confidence']).size().to_string())
    print(U.reason.value_counts().to_string())


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, 'data'))
