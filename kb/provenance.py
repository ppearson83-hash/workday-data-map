"""Source, confidence and evidence grade for every published row (MAP-004).

The rule is written out in kb/kb-contract.md ("5. Source and confidence"). This module is its
executable form: pipeline/processes.py, pipeline/apis.py and mcp/build_bundle.py tag rows with it,
and kb.validate checks the published datasets against it (check_published).
"""
import os
import re

# Allowed values. Order is strongest evidence first (used to keep the best row when deduplicating).
SOURCES = ('catalog', 'public_api_directory', 'tenant', 'workday_docs', 'inferred')
CONFIDENCES = ('high', 'medium', 'low')
GRADES = ('A', 'B', 'C', 'D')
DOCUMENTED = frozenset(SOURCES) - {'inferred'}
# Per-hop source columns on a chain row, in chain order (table -> table_to_bp -> bp -> bp_to_op -> op -> domains).
HOPS = ('table', 'table_to_bp', 'bp', 'bp_to_op', 'op', 'domains')
GRADE_TEXT = {
    'A': 'every hop documented, from a named process to an operation',
    'B': 'operation link documented; another hop inferred, or no process named',
    'C': 'process-to-operation link inferred (name match or low-confidence link)',
    'D': 'chain stops before an operation',
}

# Words in a knowledge base's free-text source that name an origin. 'general knowledge' is inferred;
# 'doc.workday.com' and 'docs' are Workday documentation.
_ORIGIN_WORDS = (
    ('catalog', re.compile(r'\bcatalog\b')),
    ('public_api_directory', re.compile(r'public_api_directory')),
    ('tenant', re.compile(r'\btenant\b')),
    ('workday_docs', re.compile(r'workday_docs|doc\.workday\.com|\bdocs?\b')),
    ('inferred', re.compile(r'inferred|general knowledge|heuristic|name[ _]match')),
)
_CONF_WORDS = {'high': 'high', 'medium': 'medium', 'med': 'medium', 'low': 'low'}


def origins(text):
    """Every origin a free-text source names, strongest first."""
    s = str(text or '').lower()
    return [o for o, rx in _ORIGIN_WORDS if rx.search(s)]


# Which named origin a mixed source text is tagged with: the one that can state the fact itself. In
# 'workday_docs+catalog' the docs state the process link and the catalog only confirms the table exists.
_SOURCE_PICK = ('tenant', 'workday_docs', 'public_api_directory', 'catalog', 'inferred')


def source_of(text, default='inferred'):
    """One source for a fact from its knowledge base's free-text source: the first of _SOURCE_PICK it names.
    'workday_docs+inferred' is workday_docs (the inferred part lowers the confidence, see confidence_of)."""
    o = origins(text)
    return next((x for x in _SOURCE_PICK if x in o), default)


def norm_confidence(v):
    """'high' | 'medium' | 'low' from a KB value ('med', 'High', ''), or None when it states none."""
    return _CONF_WORDS.get(str(v or '').strip().lower())


def confidence_of(source, text='', stated=None):
    """Confidence for a fact: what the KB states, else from the text ('(low confidence)'), else the default
    for its source: documented -> high, unless the text also names an inferred part -> medium; inferred -> low."""
    c = norm_confidence(stated)
    if c:
        return c
    m = re.search(r'\b(high|medium|med|low)\s+confidence', str(text or '').lower())
    if m:
        return _CONF_WORDS[m.group(1)]
    if source in DOCUMENTED:
        return 'medium' if 'inferred' in origins(text) else 'high'
    return 'low'


def rank(source, confidence=None):
    """Sort key, smaller is stronger: documented sources first, then by confidence."""
    return (0 if source in DOCUMENTED else 1, CONFIDENCES.index(confidence) if confidence in CONFIDENCES else 3,
            SOURCES.index(source) if source in SOURCES else 9)


def best(pairs):
    """The strongest (source, confidence) of several, or (None, None)."""
    pairs = [p for p in pairs if p and p[0]]
    return min(pairs, key=lambda p: rank(*p)) if pairs else (None, None)


def grade(hops):
    """Evidence grade of a chain row from its per-hop sources (a dict keyed by HOPS; a missing or empty hop is absent).

    D  no bp_to_op hop: the row stops before an operation.
    C  bp_to_op is inferred.
    B  bp_to_op is documented, and another hop is inferred or the row names no process (no bp hop:
       a table -> operation row, where bp_to_op is the table's operation link).
    A  the row names a process and no hop is inferred.
    """
    h = {k: v for k, v in (hops or {}).items() if v}
    link = h.get('bp_to_op')
    if not link:
        return 'D'
    if link == 'inferred':
        return 'C'
    return 'B' if 'bp' not in h or any(v == 'inferred' for v in h.values()) else 'A'


# ---------- published datasets (data/*.parquet) ----------------------------------------------
# Every relationship-like dataset the explorer publishes, with the extra columns it must carry.
PUBLISHED = {
    'apis': (),                                   # operation -> tables (best link per operation, MAP-005)
    'op_table_map': ('kb',),                      # operation -> table, one row per link and origin (MAP-005)
    'process_tables': ('kb',),                    # table -> business process
    'process_apis': ('kb',),                      # business process -> operation
    'processes': ('kb', 'evidence_grade'),        # one row per process, graded from its best links
    'process_steps': ('kb',),
    'security_groups': ('kb',),                   # security group -> typical domains
    'relationships': (),                          # table -> table (catalog foreign keys)
    'domains': (),                                # table/column -> security domain (catalog)
    'chain': ('kb', 'evidence_grade'),            # table -> process -> operation -> domains (MAP-007)
    'api_fields': (),                             # operation -> request/response fields (MAP-019)
    'security_crosswalk': (),                     # security domain -> sensitivity class -> target roles (MAP-012)
    'migration_coverage': (),                     # target column -> feed type, operation field or catalog column (MAP-009)
    'extraction_plan': (),                        # migration table -> read-only operation, in foreign-key order (MAP-016)
}


def check_published(data_dir):
    """Errors (list of str) for any published dataset with a missing, null, empty or unlisted
    source / confidence / evidence_grade, or a tenant row from a knowledge base other than Finance."""
    import duckdb
    errs = []
    con = duckdb.connect()
    for name, extra in PUBLISHED.items():
        f = os.path.join(data_dir, f'{name}.parquet')
        if not os.path.exists(f):
            errs.append(f'{name}: file missing')
            continue
        cols = {r[0] for r in con.execute(f"describe select * from read_parquet('{f}')").fetchall()}
        for col, allowed in (('source', SOURCES), ('confidence', CONFIDENCES), ('evidence_grade', GRADES)):
            if col == 'evidence_grade' and col not in extra:
                continue
            if col not in cols:
                errs.append(f'{name}: no {col} column')
                continue
            bad = con.execute(f"select {col}, count(*) from read_parquet('{f}') where {col} is null or {col} not in "
                              f"({', '.join(repr(a) for a in allowed)}) group by 1").fetchall()
            errs += [f'{name}: {n} rows with {col} {v!r} (allowed: {", ".join(allowed)})' for v, n in bad]
        if 'kb' in extra:
            if 'kb' not in cols:
                errs.append(f'{name}: no kb column')
            else:
                bad = con.execute(f"select kb, count(*) from read_parquet('{f}') where source = 'tenant' and kb <> 'finance' group by 1").fetchall()
                errs += [f'{name}: {n} tenant rows from {k} (only finance-kb/tenant/ may be tagged tenant)' for k, n in bad]
    return errs
