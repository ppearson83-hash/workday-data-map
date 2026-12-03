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
SOURCE_FIELDS = Path(__file__).resolve().parent / 'source_fields.json'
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


# A source field about a person never enters a plan this way, whatever its entry says (SEC-043 review F2).
PERSON_COLUMN = re.compile(r'(person|worker|employee|assigned|completed_by|approver|initiator|manager|delegate|'
                           r'subject|candidate|contact|user)')


def _strings(v):
    return isinstance(v, list) and bool(v) and all(isinstance(x, str) and x.strip() for x in v)


def load_source_fields(path=SOURCE_FIELDS):
    """SEC-043: fields a data source returns that the catalog lacks, each decided by security for named checks.
    Only organisation fields are taken, with their checks and domains as non-empty lists of names; anything else is
    refused, not skipped. build_plan refuses an entry for a column the catalog already holds or a check it lacks."""
    if not Path(path).is_file():
        return []
    out = []
    for e in json.loads(Path(path).read_text(encoding='utf-8'))['fields']:
        name = str(e.get('field', '')) if isinstance(e, dict) else ''
        t, _, c = name.partition('.')
        if not (IDENT.fullmatch(t) and IDENT.fullmatch(c)) or e.get('personal') is not False \
                or not _strings(e.get('checks')) or not _strings(e.get('domains')) \
                or not isinstance(e.get('label', ''), str):
            raise ValueError(f"source_fields.json: {name or e!r} needs table.column, personal false, its checks and "
                             'its domains as lists (never the whole table\'s domains: that would widen the grant)')
        if PERSON_COLUMN.search(c):
            raise ValueError(f'source_fields.json: {name} names a person; a person field never enters a plan this way')
        out.append(dict(e, table=t, column=c))
    return out


def check_source_fields(extra, cat, checks):
    """Refuse an entry the catalog already covers (its domains and label would override the catalog's), one for a
    table the catalog lacks, or one naming a check the catalogue does not hold."""
    ids = {c['check_id'] for c in checks}
    for e in extra:
        if not cat.has(e['table']):
            raise ValueError(f"source_fields.json: {e['field']}: the catalog holds no table {e['table']}")
        if cat.has(e['table'], e['column']):
            raise ValueError(f"source_fields.json: {e['field']} is in the catalog; its catalog domains apply")
        unknown = sorted(set(e['checks']) - ids)
        if unknown:
            raise ValueError(f"source_fields.json: {e['field']} names checks the catalogue lacks: {', '.join(unknown)}")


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


WQL_FROM = re.compile(r'(?is)\bfrom\s+([A-Za-z_][A-Za-z0-9_]*)')
SOURCE = re.compile(r'^(wql|op|report|rest):[A-Za-z0-9][A-Za-z0-9_.:/-]{0,110}$')   # within pull_record.NAME, no '..'
GET_OP = re.compile(r'^[A-Za-z][A-Za-z0-9_]*\.get_[A-Za-z][A-Za-z_-]*$', re.I)


def wql_froms(query):
    """The data sources a WQL query reads: FROM names outside string literals and comments (the gate uses this too)."""
    q = re.sub(r"'(?:[^']|'')*'|\"[^\"]*\"", "''", query or '')
    q = re.sub(r'--[^\n]*|/\*.*?\*/', ' ', q, flags=re.S)
    return WQL_FROM.findall(q)


def valid_source(s):
    """A source the gate can read: a name the pull record holds, no '..', and an op: source only a Get_ operation."""
    return bool(SOURCE.match(s)) and '..' not in s and (not s.startswith('op:') or bool(GET_OP.match(s[3:])))


def _health_module(name):
    """health/<name>.py loaded by path under its own name, so the top-level capture/ folder cannot shadow it."""
    import importlib.util
    key = f'_health_{name}'
    if key not in sys.modules:
        if str(ROOT / 'health') not in sys.path:
            sys.path.insert(0, str(ROOT / 'health'))  # capture.py imports runner by name
        spec = importlib.util.spec_from_file_location(key, ROOT / 'health' / f'{name}.py')
        sys.modules[key] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[key])
    return sys.modules[key]


def _tenant_filled(chk, settings):
    """The check with its {{tenant:<key>}} values filled from the tenant settings (TH-034), so a report or source named
    by a setting is the real name the gate checks. A check whose setting is missing keeps its template: its source
    holds '{{' and is refused by valid_source, as the runner skips the check without a call."""
    runner = _health_module('runner')
    if settings is None:
        settings = _health_module('capture').tenant_settings()
    try:
        return runner.fill_tenant(chk, settings) if runner.tenant_keys(chk) else chk
    except KeyError:
        return chk


def load_health(packs_dir=HEALTH_PACKS, settings=None):
    """{pack: [{'id', 'sources'}]} from the health check packs (the example pack is a fixture, not a pack). Every query
    of a check counts (population, failing, join and any other). Tenant settings: `settings`, else the file
    HEALTH_TENANT_SETTINGS_FILE names (health/capture.py); health/live.py points it at <store>/tenant_settings.json
    for its run. Without settings a check named by a setting keeps its template source, which the gate refuses."""
    out = {}
    for f in sorted(Path(packs_dir).glob('*.json')):
        d = json.loads(f.read_text())
        if not isinstance(d, dict) or not d.get('checks') or d.get('pack') == 'example':
            continue
        out[d['pack']] = [{'id': c['id'], 'sources': sorted(set(_query_sources(_tenant_filled(c, settings))))} for c in d['checks']]
    return out


def _query_sources(node):
    """Every source the queries anywhere inside a check read."""
    if isinstance(node, list):
        return [s for x in node for s in _query_sources(x)]
    if not isinstance(node, dict):
        return []
    out = [s for k, v in node.items() if k != 'args' for s in _query_sources(v)]
    a, tool = node.get('args') or {}, node.get('tool')
    if tool == 'tenant_wql_query':
        out += [f'wql:{m}' for m in wql_froms(a.get('query', ''))]
    elif tool == 'tenant_soap_get':
        out.append(f"op:{a.get('service', '')}.{a.get('operation', '')}")
    elif tool == 'tenant_run_report':
        out.append(f"report:{a.get('report', '')}")
    elif tool == 'tenant_rest_get':   # the tool's arguments are service, version and resource (the gate's rest: name)
        if a.get('service'):
            out.append(f"rest:{a.get('service')}/{a.get('version', '')}/{str(a.get('resource', '')).strip('/')}")
        else:
            out.append(f"rest:{str(a.get('path', '')).lstrip('/')}")
    return out


def health_tables(data=DATA):
    import duckdb
    return {i: list(t or []) for i, t in duckdb.connect().execute(
        f"select id, tables from read_parquet('{data / 'health_checks.parquet'}')").fetchall()}




def op_domains(paths=OPERATIONS):
    """{operation id, lower case: (frozenset of domains, any one of which secures the read, hint)} from the KB
    snapshots. Only read operations (kind get, read_only True) give domains; a cell lists alternatives split by '|'.
    Self-service domains are dropped, and a business process domain (Process: ...) only stands when no other
    alternative does. The plan still grants only Get and View on it. Rows that disagree give no domain."""
    out, seen = {}, {}
    for f in paths:
        with open(f, newline='', encoding='utf-8') as fh:
            for r in csv.DictReader(fh):
                k = r['op_id'].lower()
                read = r.get('kind') == 'get' and str(r.get('read_only')).lower() == 'true'
                ds = [d for d in _refs(r.get('security_domain')) if read and not NOT_FOR_INTEGRATION.match(d)]
                ds = frozenset([d for d in ds if not d.startswith('Process:')] or ds)
                h = (r.get('security_domain_hint') or '').strip()
                old = out.get(k, (frozenset(), ''))
                if ds and old[0] and ds != old[0]:
                    seen[k] = True
                out[k] = (ds or old[0], h or old[1])
    return {k: ((frozenset(), v[1]) if seen.get(k) else v) for k, v in out.items()}


def _refs(cell):
    return [x.strip() for x in (cell or '').split('|') if x.strip()]


def build_plan(selected, checks=None, cat=None, health=None, htables=None, ops=None, extra=None):
    """selected: pack names (case and punctuation ignored), check ids, `health:<pack>` or health check ids."""
    checks = checks or load_checks()
    cat = cat or default_catalog()
    extra = load_source_fields() if extra is None else extra
    check_source_fields(extra, cat, checks)
    added = {}                                                # field -> its domains, only where an entry added it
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
        for e in extra:                                       # SEC-043: a source field security added for this check
            if c['check_id'] in e['checks']:
                f.add((e['table'], e['column']))
                added[f"{e['table']}.{e['column']}"] = set(e['domains'])
        fields |= f
        tables |= t - {tt for tt, _ in f}
        if u:
            unresolved[c['check_id']] = u
        sources |= set(_refs(c['data_sources'])) | {f'op:{o}' for o in _refs(c['op_ids'])}
    htables = health_tables() if htables is None and want_health else (htables or {})
    not_read, bad_sources = {}, {}
    for hid, (_, hc) in sorted(want_health.items()):
        named = htables.get(hid, [])
        if not [t for t in named if cat.has(t)]:
            # Nothing in the map says what this check reads, so the notice could not name it: none of its sources
            # enter the plan and it is not run.
            not_read[hid] = 'the map records no catalog table for this check'
            continue
        tables |= {t for t in named if cat.has(t)} - {tt for tt, _ in fields}
        if [t for t in named if not cat.has(t)]:
            unresolved[hid] = [t for t in named if not cat.has(t)]
        for s in hc['sources']:
            if valid_source(s):
                sources.add(s)
            else:
                bad_sources.setdefault(hid, []).append(s)
    for c in rows:   # the same rule for the assessment catalogue's own sources
        for s in set(_refs(c['data_sources'])) | {f'op:{o}' for o in _refs(c['op_ids'])}:
            if s in sources and not valid_source(s):
                sources.discard(s)
                bad_sources.setdefault(c['check_id'], []).append(s)
    # Each item (a field, or a whole table named without a field) needs one of its domains.
    needs = {f'{t}.{c}': set(cat.domains(t, c)) for t, c in fields}
    needs.update({t: set(cat.domains(t)) for t in tables})
    needs.update(added)                                       # SEC-043: its own domains, never the table's
    no_domain = sorted(k for k, v in needs.items() if not v)
    fallback = sorted(k for k, v in needs.items() if v and all(NOT_FOR_INTEGRATION.match(d) for d in v))
    needs = {k: ({d for d in v if not NOT_FOR_INTEGRATION.match(d)} or v) for k, v in needs.items()}
    # An operation read needs its own domain where the KB records it (SEC-033); the rest are listed for the customer.
    ops = op_domains() if ops is None else ops
    unknown, hints = [], {}
    for s in sorted(sources):
        ds, hint = ops.get(s[3:].lower(), (frozenset(), '')) if s.startswith('op:') else (frozenset(), '')
        if ds:
            needs[s] = set(ds)
        elif s.startswith(('op:', 'report:', 'rest:')):
            unknown.append(s)
            if hint:
                hints[s] = hint
    if not rows and not sources and not tables:
        raise ValueError(f'none of the chosen checks can be read: {", ".join(sorted(not_read)) or "no tables or sources"}')
    domains = _cover({k: v for k, v in needs.items() if v})
    plan = {
        'packs': sorted({c['pack'] for c in rows} | {HEALTH_PREFIX + p for p, _ in want_health.values()}),
        'selected': sorted(selected), 'checks': sorted([c['check_id'] for c in rows] + list(want_health)),
        'domains': [{'domain': d, 'permissions': list(READ_PERMISSIONS)} for d in domains],
        'fields': sorted(f'{t}.{c}' for t, c in fields), 'tables': sorted(tables),
        'sources': sorted(sources), 'unresolved': unresolved, 'no_domain_in_catalog': no_domain, 'fallback': fallback,
    }
    # Keys added by SEC-033 appear only when they hold something, so the hash of an assessment-only plan is unchanged.
    for k, v in (('source_domain_unknown', unknown), ('source_domain_hints', hints), ('not_read', not_read),
                 ('invalid_sources', bad_sources)):
        if v:
            plan[k] = v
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


ADVISORY = ('plan_sha256', 'source_domain_unknown', 'source_domain_hints')   # notes for the customer, not grants


def plan_hash(plan):
    body = {k: v for k, v in plan.items() if k not in ADVISORY}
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
