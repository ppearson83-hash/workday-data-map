#!/usr/bin/env python3
"""SEC-020: the least-privilege read plan for a check pack.

For the packs chosen, this reads the `data_needed` column of the check catalogue (kb/library/assessment/checks.csv,
formerly consultant-in-a-box/check_catalogue.csv), resolves every field it names against the map's catalog
(data/columns.parquet, data/tables.parquet), and picks the smallest set of Workday security domains that lets an
integration user see every field. Every domain is granted Get (integration permission) and View (report/task
permission) only. A Put or Modify permission never appears: `assert_read_only` refuses a plan that holds one.

    python3 security/pull_gate/pull_plan.py --list-packs
    python3 security/pull_gate/pull_plan.py "Org design" "Pay equity"            # the domain list, one per line
    python3 security/pull_gate/pull_plan.py "Org design" --json                  # domains, fields, sources, unresolved

Health check packs (health/packs/*.json, SEC-033) are chosen as `health:<pack>` (or by HC id): each check adds the
tables data/health_checks.parquet names and the sources its queries read. An `op:` source adds its operation's
security domain when the KB records one (kb/snapshot/*/apis/operations.csv); otherwise it is listed in
`source_domain_unknown` with the KB's hint, for the customer to declare in the config's data_source_domains.

    python3 security/pull_gate/pull_plan.py health:people_data "Org design" --json

The plan is what the customer builds the integration user's security group from, what the staff notice lists
(pull_notice.py) and what the gate compares the credential with (pull_gate.py).
"""
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / 'kb' / 'library' / 'assessment' / 'checks.csv'
DATA = ROOT / 'data'
HEALTH_PACKS = ROOT / 'health' / 'packs'
OPERATIONS = sorted((ROOT / 'kb' / 'snapshot').glob('*/apis/operations.csv'))
HEALTH_PREFIX = 'health:'
READ_PERMISSIONS = ('Get', 'View')            # integration Get, report/task View
WRITE_PERMISSIONS = ('Put', 'Modify')          # never granted by a pull plan
IDENT = re.compile(r'[a-z][a-z0-9_]*')
# Domains an integration user should not hold: self-service ones only ever show the user's own record, and the
# support domain is Workday's own. A field secured only by these keeps them, and the plan says so in `fallback`.
NOT_FOR_INTEGRATION = re.compile(r'^(Self-Service:|Audits: Workday Support$)')


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')


def load_checks(path=CATALOGUE):
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def packs(checks=None):
    out = {}
    for c in checks or load_checks():
        out.setdefault(c['pack'], []).append(c['check_id'])
    return out


class Catalog:
    """Table and column domains from the map (data/*.parquet)."""

    def __init__(self, data=DATA):
        import duckdb
        con = duckdb.connect()
        self.tables = {t: list(d or []) for t, d in con.execute(
            f"select table_name, domains from read_parquet('{data / 'tables.parquet'}')").fetchall()}
        self.columns = {}
        for t, c, d in con.execute(
                f"select table_name, column_name, column_domains from read_parquet('{data / 'columns.parquet'}')").fetchall():
            self.columns[(t, c)] = list(d or [])
        self.cols_of = {}
        for t, c in self.columns:
            self.cols_of.setdefault(t, set()).add(c)

    def has(self, t, c=None):
        return t in self.tables if c is None else (t, c) in self.columns

    def domains(self, t, c=None):
        """Any one of these domains makes the field (or the table) visible."""
        if c is not None and self.columns.get((t, c)):
            return self.columns[(t, c)]
        return self.tables.get(t, [])


_CATALOG = []


def default_catalog():
    if not _CATALOG:
        _CATALOG.append(Catalog())
    return _CATALOG[0]


def parse_data_needed(text, cat):
    """Free text such as 'worker.gender, rating; position.compensation_grade, location' -> (fields, tables, unresolved).

    Segments split on ';'. A `table.column` token sets the segment's current table; a bare token is a column of the
    current table, else a column of another table the row names, else a whole table, else unresolved prose
    (things the catalog does not hold, such as 'BP security policy (not in catalog)'). 'a/b' is two columns.
    """
    fields, tables, unresolved = set(), set(), []
    named = {m.group(1) for m in re.finditer(r'\b([a-z][a-z0-9_]*)\.[a-z]', text or '') if cat.has(m.group(1))}
    for seg in (text or '').split(';'):
        seg = re.sub(r'\([^)]*\)', '', seg)          # drop asides such as '(stub in catalog)'
        current = None
        for raw in seg.split(','):
            tok = raw.strip()
            if not tok:
                continue
            m = re.fullmatch(r'([a-z][a-z0-9_]*)\.([a-z0-9_/*]+)', tok)
            if m and cat.has(m.group(1)):
                current = m.group(1)
                cols = m.group(2).split('/')
                stem = cols[0].rsplit('_', 1)[0] if len(cols) > 1 else ''
                for i, c in enumerate(cols):
                    c = c if i == 0 or cat.has(current, c) else f'{stem}_{c}'
                    (fields.add((current, c)) if cat.has(current, c) else unresolved.append(f'{current}.{c}'))
                continue
            if IDENT.fullmatch(tok.split('/')[0]):
                parts = tok.split('/')
                if current and all(cat.has(current, p) or cat.has(current, f"{parts[0].rsplit('_', 1)[0]}_{p}") for p in parts):
                    stem = parts[0].rsplit('_', 1)[0]
                    for i, p in enumerate(parts):
                        fields.add((current, p if cat.has(current, p) else f'{stem}_{p}'))
                    continue
                if current is None and cat.has(tok):
                    tables.add(tok); current = tok; continue
                other = [t for t in sorted(named) if t != current and cat.has(t, tok)]
                if len(other) == 1:
                    fields.add((other[0], tok)); continue
                if cat.has(tok):
                    tables.add(tok); current = current or tok; continue
            unresolved.append(tok)
    return fields, tables, unresolved


def load_health(packs_dir=HEALTH_PACKS):
    """{pack: [{'id', 'sources'}]} from the health check packs (the example pack is a fixture, not a pack)."""
    out = {}
    for f in sorted(Path(packs_dir).glob('*.json')):
        d = json.loads(f.read_text())
        if not isinstance(d, dict) or not d.get('checks') or d.get('pack') == 'example':
            continue
        out[d['pack']] = [{'id': c['id'], 'sources': sorted({s for k in ('population', 'failing')
                                                              for s in _query_sources(c.get(k))})}
                          for c in d['checks']]
    return out


def _query_sources(q):
    if not isinstance(q, dict):
        return []
    a, tool = q.get('args') or {}, q.get('tool')
    if tool == 'tenant_wql_query':
        return [f'wql:{m}' for m in re.findall(r'\bFROM\s+([A-Za-z][A-Za-z0-9_]*)', a.get('query', ''), re.I)]
    if tool == 'tenant_soap_get':
        return [f"op:{'.'.join(x for x in (a.get('service'), a.get('operation')) if x)}"]
    if tool == 'tenant_run_report':
        return [f"report:{a.get('report', '')}"]
    if tool == 'tenant_rest_get':
        return [f"rest:{a.get('path', '').lstrip('/')}"]
    return []


def health_tables(data=DATA):
    import duckdb
    return {i: list(t or []) for i, t in duckdb.connect().execute(
        f"select id, tables from read_parquet('{data / 'health_checks.parquet'}')").fetchall()}


def op_domains(paths=OPERATIONS):
    """{operation id, lower case: (security domain or '', hint)} from the KB snapshots."""
    out = {}
    for f in paths:
        with open(f, newline='', encoding='utf-8') as fh:
            for r in csv.DictReader(fh):
                d, h = (r.get('security_domain') or '').strip(), (r.get('security_domain_hint') or '').strip()
                old = out.get(r['op_id'].lower(), ('', ''))
                out[r['op_id'].lower()] = (d or old[0], h or old[1])
    return out


def _refs(cell):
    return [x.strip() for x in (cell or '').split('|') if x.strip()]


def build_plan(selected, checks=None, cat=None, health=None, htables=None, ops=None):
    """selected: pack names (case and punctuation ignored), check ids, `health:<pack>` or health check ids."""
    checks = checks or load_checks()
    cat = cat or default_catalog()
    by_pack = {slug(p): p for p in packs(checks)}
    hpacks = load_health() if health is None else health
    hcs = {c['id']: (p, c) for p, cs in hpacks.items() for c in cs}
    want_packs, want_ids, want_health = set(), set(), {}
    for s in selected:
        if s.startswith(HEALTH_PREFIX) and s[len(HEALTH_PREFIX):] in hpacks:
            want_health.update({c['id']: (s[len(HEALTH_PREFIX):], c) for c in hpacks[s[len(HEALTH_PREFIX):]]})
        elif slug(s) in by_pack:
            want_packs.add(by_pack[slug(s)])
        elif any(c['check_id'] == s for c in checks):
            want_ids.add(s)
        elif s in hcs:
            want_health[s] = hcs[s]
        else:
            raise ValueError(f'unknown pack or check: {s!r} (packs: {", ".join(sorted(packs(checks)))}; health packs: '
                             f'{", ".join(HEALTH_PREFIX + p for p in sorted(hpacks))})')
    rows = [c for c in checks if c['pack'] in want_packs or c['check_id'] in want_ids]
    if not rows and not want_health:
        raise ValueError('choose at least one pack or check')
    fields, tables, unresolved, sources = set(), set(), {}, set()
    by_id = {c['check_id']: c for c in checks}
    for c in rows:
        text = c['data_needed']
        same = re.fullmatch(r'\s*as ([A-Z]+-\d+)\s*', text or '')
        if same and same.group(1) in by_id:                  # 'as PE-02': the same data as that check
            text = by_id[same.group(1)]['data_needed']
        f, t, u = parse_data_needed(text, cat)
        # The keyed column_refs are the validated reading of the same text; they only ever add to it.
        for ref in _refs(c['column_refs']):
            tt, cc = ref.split('.', 1)
            if cat.has(tt, cc):
                f.add((tt, cc))
        fields |= f
        tables |= t - {tt for tt, _ in f}
        if u:
            unresolved[c['check_id']] = u
        sources |= set(_refs(c['data_sources'])) | {f'op:{o}' for o in _refs(c['op_ids'])}
    htables = health_tables() if htables is None and want_health else (htables or {})
    for hid, (_, hc) in sorted(want_health.items()):
        sources |= set(hc['sources'])
        named = htables.get(hid, [])
        tables |= {t for t in named if cat.has(t)} - {tt for tt, _ in fields}
        if [t for t in named if not cat.has(t)] or not named:
            unresolved[hid] = [t for t in named if not cat.has(t)] or ['no tables recorded for this health check']
    # Each item (a field, or a whole table named without a field) needs one of its domains.
    needs = {f'{t}.{c}': set(cat.domains(t, c)) for t, c in fields}
    needs.update({t: set(cat.domains(t)) for t in tables})
    no_domain = sorted(k for k, v in needs.items() if not v)
    fallback = sorted(k for k, v in needs.items() if v and all(NOT_FOR_INTEGRATION.match(d) for d in v))
    needs = {k: ({d for d in v if not NOT_FOR_INTEGRATION.match(d)} or v) for k, v in needs.items()}
    # An operation read needs its own domain where the KB records it (SEC-033); the rest are listed for the customer.
    ops = op_domains() if ops is None else ops
    unknown, hints = [], {}
    for s in sorted(sources):
        if s.startswith('op:') and ops.get(s[3:].lower(), ('', ''))[0]:
            needs[s] = {ops[s[3:].lower()][0]}
        elif s.startswith(('op:', 'report:', 'rest:')):
            unknown.append(s)
            if s.startswith('op:') and ops.get(s[3:].lower(), ('', ''))[1]:
                hints[s] = ops[s[3:].lower()][1]
    domains = _cover({k: v for k, v in needs.items() if v})
    plan = {
        'packs': sorted({c['pack'] for c in rows} | {HEALTH_PREFIX + p for p, _ in want_health.values()}),
        'selected': sorted(selected), 'checks': sorted([c['check_id'] for c in rows] + list(want_health)),
        'domains': [{'domain': d, 'permissions': list(READ_PERMISSIONS)} for d in domains],
        'fields': sorted(f'{t}.{c}' for t, c in fields), 'tables': sorted(tables),
        'sources': sorted(sources), 'unresolved': unresolved, 'no_domain_in_catalog': no_domain, 'fallback': fallback,
        'source_domain_unknown': unknown, 'source_domain_hints': hints,
    }
    assert_read_only(plan)
    plan['plan_sha256'] = plan_hash(plan)
    return plan


def _cover(needs):
    """Smallest domain set (greedy set cover, deterministic) so every item has one of its domains."""
    left, chosen = dict(needs), []
    while left:
        count = {}
        for opts in left.values():
            for d in opts:
                count[d] = count.get(d, 0) + 1
        best = sorted(count, key=lambda d: (-count[d], d))[0]
        chosen.append(best)
        left = {k: v for k, v in left.items() if best not in v}
    return sorted(chosen)


def assert_read_only(plan):
    for d in plan['domains']:
        bad = [p for p in d['permissions'] if p not in READ_PERMISSIONS]
        if bad or any(p in WRITE_PERMISSIONS for p in d['permissions']):
            raise ValueError(f"{d['domain']}: a pull plan grants Get and View only, not {bad}")


def plan_hash(plan):
    body = {k: v for k, v in plan.items() if k != 'plan_sha256'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def main(argv):
    if '--list-packs' in argv:
        for p, ids in sorted(packs().items()):
            print(f'{p}\t{len(ids)} checks\t{", ".join(ids)}')
        for p, cs in sorted(load_health().items()):
            print(f'{HEALTH_PREFIX}{p}\t{len(cs)} checks\t{", ".join(c["id"] for c in cs)}')
        return 0
    sel = [a for a in argv if not a.startswith('--')]
    plan = build_plan(sel)
    if '--json' in argv:
        print(json.dumps(plan, indent=1))
    else:
        for d in plan['domains']:
            print(f"{d['domain']}\t{' + '.join(d['permissions'])}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
