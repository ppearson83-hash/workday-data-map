"""Derive data/health_checks.parquet from the health check catalogue (backlog/health/checks.json).

Usage: python pipeline/health_checks.py backlog/health/checks.json data

Publishes the check definitions only, never anything read from a tenant (SEC-003):
- Keeps the tenant-free fields in COLUMNS. Drops evidence, evidence_package, source_checks, frequency,
  query.fields/logic/confidence and every other field.
- query_source: drops clauses that point at the demo tenant capture (tenant_*.csv files, "capture").
- REWRITES replaces security group names that also appear in the demo tenant capture with generic wording.
- scrub() then checks every published string against BANNED and the build fails on any hit, so a new
  check that mentions the capture or one of its group names cannot reach the public site unnoticed.
- WHY_COLUMNS (why a check matters, in plain English for an HR/Finance/IT leader) are required: the build fails when
  one is empty, when impact_area is not in IMPACT_AREAS, or when the source citation says "tenant".
The output is a pure function of checks.json, so rebuilds are byte-identical with the pinned packages.
"""
import json, re, sys
import pandas as pd

COLUMNS = ['id', 'title', 'pillar', 'domain', 'severity', 'risk', 'metric', 'threshold_green', 'threshold_amber',
           'threshold_red', 'query_type', 'query_source', 'frameworks', 'tables', 'existing_ref', 'fix_hint', 'personas',
           'why_it_matters', 'business_risk', 'affected', 'next_step', 'source', 'impact_area']
# The "why" of a check: required, non-empty, written without anything read from a tenant.
WHY_COLUMNS = ('why_it_matters', 'business_risk', 'affected', 'next_step', 'source', 'impact_area')
IMPACT_AREAS = ('Compliance', 'Financial accuracy', 'Payroll accuracy', 'Security', 'Data quality',
                'Operational resilience', 'Employee experience')
# What health/catalogue.json (bundled into the private /health function) keeps of each row.
# frameworks feeds the per-framework table of the score (health/score.mjs).
CATALOGUE_KEYS = ('id', 'title', 'pillar', 'domain', 'severity', 'frameworks', 'fix_hint') + WHY_COLUMNS
LIST_COLUMNS = ('frameworks', 'tables', 'personas')

# Text that must never be published: demo tenant provenance and group names from its capture.
BANNED = [
    ('demo_tenant', re.compile(r'(?i)\bdemo[ _-]?tenant\b')),
    ('capture', re.compile(r'(?i)captur')),
    ('capture_file', re.compile(r'(?i)\btenant_\w+|\.csv\b')),
    ('group_implementers', re.compile(r'(?i)\bimplementers?\b')),
    ('group_issg', re.compile(r'(?i)\bissgs?\b')),
    ('group_accountant', re.compile(r'(?i)\baccountants?\b')),
]
# A query_source clause that names the capture is dropped whole.
CAPTURE_CLAUSE = re.compile(r'(?i)captur|\btenant_\w+|\.csv\b|demo[ _-]?tenant')
# Generic wording in place of capture group names. The group names themselves (Implementers, Accountant) are
# rewritten only in these reviewed phrases, so a new mention fails the scrub. "implementer" (the role) and
# ISSG (the Workday security group type) are generic words and are rewritten wherever they appear.
REWRITES = [
    (re.compile(r'\bremoves Implementers from production\b'), 'removes implementation partner access from production'),
    (re.compile(r'\bany Implementers, Manager or broad group\b'), 'any implementation partner, Manager or broad group'),
    (re.compile(r'\bGeneral ledger accountant\b'), 'General ledger owner'),
    (re.compile(r'\bimplementer\b'), 'implementation partner'),
    (re.compile(r'\bImplementer\b'), 'Implementation partner'),
    (re.compile(r'\bISSGs\b'), 'integration system security groups'),
    (re.compile(r'\bISSG\b'), 'integration system security group'),
    # Workday product names that contain the word "Tenant": published in generic wording so the SEC-003 scanner's
    # tenant_provenance rule needs no clearance (adding one is a security-boundary change for the owner).
    (re.compile(r'\bTenant Analyzer Validations\b'), 'Workday delivered configuration analyzer (validations report)'),
    (re.compile(r'\bView Tenant Setup - System\b'), 'system setup view (user activity logging setting)'),
]


def rewrite(text):
    for rx, new in REWRITES:
        text = rx.sub(new, text)
    return text


def clauses(text):
    """Split on ';' and ' plus ' outside parentheses."""
    out, depth, cur, i = [], 0, '', 0
    while i < len(text):
        ch = text[i]
        depth += ch == '('
        depth -= ch == ')' and depth > 0
        if depth == 0:
            m = re.match(r'\s*;\s*|,?\s+plus\s+', text[i:])
            if m and m.end():
                out.append(cur); cur = ''; i += m.end(); continue
        cur += ch; i += 1
    return out + [cur]


def clean_source(text):
    """Drop the clauses that name the capture; text without such a clause is kept as written."""
    text = (text or '').strip()
    if not CAPTURE_CLAUSE.search(text):
        return text
    return '; '.join(c.strip() for c in clauses(text) if c.strip() and not CAPTURE_CLAUSE.search(c))


def dedup(xs):
    out = []
    for x in xs or []:
        x = rewrite(str(x).strip())
        if x and x not in out:
            out.append(x)
    return out


def derive(catalogue):
    """Rows for health_checks.parquet, sorted by id, holding only COLUMNS."""
    rows = []
    for c in catalogue['checks']:
        q, t = c.get('query') or {}, c.get('threshold') or {}
        txt = lambda v: rewrite(str(v or '').strip())
        rows.append(dict(
            id=c['id'], title=txt(c['title']), pillar=c['pillar'], domain=c['domain'], severity=int(c['severity']),
            risk=txt(c.get('risk')), metric=txt(c.get('metric')),
            threshold_green=txt(t.get('green')), threshold_amber=txt(t.get('amber')), threshold_red=txt(t.get('red')),
            query_type=txt(q.get('type')), query_source=rewrite(clean_source(q.get('source'))),
            frameworks=dedup(c.get('frameworks')), tables=dedup(c.get('tables')),
            existing_ref=txt(c.get('existing_ref')), fix_hint=txt(c.get('fix_hint')), personas=dedup(c.get('personas')),
            **{k: txt(c.get(k)) for k in WHY_COLUMNS}))
    return sorted(rows, key=lambda r: r['id'])


def scrub(rows):
    """(id, column, rule, text) for every published string that matches BANNED, and for every missing or invalid
    WHY_COLUMNS value; empty means clean."""
    hits = []
    for r in rows:
        if set(r) != set(COLUMNS):
            hits.append((r.get('id'), ','.join(sorted(set(r) ^ set(COLUMNS))), 'columns', 'unexpected or missing columns'))
        for k in WHY_COLUMNS:
            v = r.get(k)
            if not isinstance(v, str) or not v.strip():
                hits.append((r.get('id'), k, 'why_missing', repr(v)))
            elif k == 'impact_area' and v not in IMPACT_AREAS:
                hits.append((r.get('id'), k, 'impact_area', v))
            elif k == 'source' and re.search(r'(?i)\btenant', v):  # a citation never names a tenant (scan_public tenant_provenance)
                hits.append((r.get('id'), k, 'source_tenant', v))
        for k, v in r.items():
            for s in (v if isinstance(v, list) else [v]):
                if not isinstance(s, str):
                    continue
                for rule, rx in BANNED:
                    if rx.search(s):
                        hits.append((r['id'], k, rule, s))
    return hits


def frame(rows):
    df = pd.DataFrame(rows, columns=COLUMNS)
    df['severity'] = df['severity'].astype('int32')
    return df


def main(argv):
    src, out = argv[1], argv[2]
    rows = derive(json.load(open(src, encoding='utf-8')))
    hits = scrub(rows)
    if hits:
        for h in hits:
            print(f'health_checks scrub: {h[0]} [{h[1]}] {h[2]}: {h[3][:160]!r}', file=sys.stderr)
        sys.exit(f'health_checks: {len(hits)} published values mention the demo tenant capture or lack a valid "why" field; '
                 'fix REWRITES or the catalogue')
    frame(rows).to_parquet(f'{out}/health_checks.parquet', index=False, compression='zstd')
    if len(argv) > 3:  # trimmed, scrubbed catalogue bundled into the private /health function (never the raw checks.json)
        cat = json.load(open(src, encoding='utf-8'))
        trimmed = {'catalogue_version': cat['catalogue_version'], 'source': 'derived by pipeline/health_checks.py',
                   'checks': [{k: r[k] for k in CATALOGUE_KEYS} for r in rows]}
        with open(argv[3], 'w', encoding='utf-8') as f:
            json.dump(trimmed, f, indent=1, ensure_ascii=False); f.write('\n')
    print('health_checks:', len(rows), 'checks')


if __name__ == '__main__':
    main(sys.argv)
