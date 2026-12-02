"""Read-only access to the Workday data map (data/*.parquet) via DuckDB."""
import functools, os, re
import duckdb

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DATA = os.path.join(REPO, 'data')

# Domains that exist on hundreds of fields and never help an ISSG design.
NOISE = re.compile(r'^(Audits: Workday Support|Internal Requests|Self-Service|Reports: Learning Record|hiredscore)', re.I)
# Prefer the domains a functional consultant would actually grant to an integration security group.
PREFER = ['Person Data:', 'Worker Data:', 'Public Reporting Items', 'Reports:', 'Process:', 'Set Up:']


@functools.lru_cache(maxsize=1)
def con():
    c = duckdb.connect()
    for t in ('columns', 'tables', 'apis', 'domains'):
        c.sql(f"create view {t} as select * from '{os.path.join(DATA, t + '.parquet')}'")
    return c


@functools.lru_cache(maxsize=None)
def column(table, col):
    r = con().execute("select table_name, column_name, field, data_type, key, ref_tables, column_domains, description "
                      "from columns where table_name=? and column_name=?", [table, col]).fetchone()
    if not r:
        return None
    keys = ['table', 'column', 'field', 'data_type', 'key', 'ref_tables', 'domains', 'description']
    return dict(zip(keys, r))


def best_domain(domains):
    """One domain per field is enough to grant access; pick the most specific, least noisy one."""
    ds = [d for d in (domains or []) if not NOISE.search(d)]
    for p in PREFER:
        for d in ds:
            if d.startswith(p):
                return d
    return ds[0] if ds else None


def search_columns(text, tables=('worker',), limit=5):
    """Fallback resolver: token overlap between a spec field and catalog field labels."""
    toks = [t for t in re.findall(r'[a-z0-9]+', text.lower()) if len(t) > 2]
    if not toks:
        return []
    score = ' + '.join(f"(case when lower(field) like '%{t}%' then 1 else 0 end)" for t in toks)
    q = (f"select table_name, column_name, field, {score} as s from columns "
         f"where table_name in ({','.join('?' * len(tables))}) and key is null "
         f"order by s desc, length(field) limit {int(limit)}")
    return [dict(table=a, column=b, field=c, score=s / len(toks)) for a, b, c, s in con().execute(q, list(tables)).fetchall() if s]


def read_apis_for(tables):
    if not tables:
        return []
    q = ("select name, segment, verb, object from apis where read_only and "
         "list_has_any(tables, ?::varchar[]) and verb in ('get') order by length(name) limit 15")
    return [dict(name=a, segment=b, verb=c, object=d) for a, b, c, d in con().execute(q, [list(tables)]).fetchall()]
