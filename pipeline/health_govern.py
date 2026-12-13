#!/usr/bin/env python3
"""Govern the health check catalogue (TH-016): fail the build when backlog/health/checks.json stops being
comparable or trustworthy.

usage: python pipeline/health_govern.py            check; exit 1 and list every problem
       python pipeline/health_govern.py --accept   after a version bump: record the new catalogue in the lock

What fails (each message starts with its rule name):
  ids       an id is malformed, duplicated, on the wrong pillar letter, both active and retired, or reuses a number;
            an id in the lock is gone from the catalogue without an entry under "retired" (removed or renumbered);
            a retired id is active again or dropped from "retired"; a newly retired id's retired_in is not this version
  personas  a raw persona check (backlog/health/checks/*.json) is neither merged (source_checks) nor dropped
  tables    a check names a table that is not in data/tables.parquet
  operations a check's query names an operation that is not in data/apis.parquet (built from the private operations list) or is
            not marked read_only there, or its query type is not one of the read-only kinds
  shape     severity 5 above the limit, or a pillar below its floor (limits in backlog/health/governance.json)
  basis     a check's threshold has no source tag (threshold_basis) in the ASM-007 benchmark library format
  person    a check has no output_level (aggregate, organisation, restricted: ASM-019's levels); its evidence lists
            people (worker, employee, payee or delegator ids) but it is not restricted; or a restricted check has no
            legitimate_reasons list (cases that count as green) or no remediation naming the contact role and saying
            that no pay is paused, held or changed on the finding alone (TH-021)
  version   the catalogue differs from backlog/health/catalogue_lock.json without a higher catalogue_version,
            or the lock was not updated after the bump (run --accept)

A higher catalogue_version is what makes earlier runs restate: the score refuses to compare runs across catalogue
versions (NotComparable) until the earlier one is restated, and /health marks such points as restated (SCORE.md).
Standard library only apart from reading data/tables.parquet.
"""
import csv, glob, hashlib, json, os, re, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CATALOGUE = os.path.join(ROOT, 'backlog', 'health', 'checks.json')
LOCK = os.path.join(ROOT, 'backlog', 'health', 'catalogue_lock.json')
LIMITS = os.path.join(ROOT, 'backlog', 'health', 'governance.json')
TABLES = os.path.join(ROOT, 'data', 'tables.parquet')
# SEC-035: the raw operations list is private; data/apis.parquet is built from it with the same names and flags.
OPERATIONS = os.path.join(ROOT, 'data', 'apis.parquet')

PILLARS = {'D': 'data', 'C': 'config', 'I': 'integration'}
ID_RE = re.compile(r'^HC-([DCI])-(\d{3})$')
VERSION_RE = re.compile(r'^\d+(\.\d+)*$')
# How a check may read a tenant. All five are reads: WQL and RaaS cannot write, NativeAudit runs a delivered
# report, and SOAP operations are checked one by one against the operations list below.
QUERY_TYPES = ('WQL', 'RaaS', 'SOAP', 'REST', 'NativeAudit')
# Same five types and population keys as assessment/benchmarks/library.py (ASM-007); kept in step by a test.
BASIS_TYPES = ('benchmark', 'regulation', 'framework', 'practice', 'heuristic')
POPULATION_KEYS = ('org_size_min', 'org_size_max', 'sector', 'year')
TOKEN_RE = re.compile(r'[A-Za-z0-9]+(?:[_-][A-Za-z0-9]+)+')
REST_WRITE_RE = re.compile(r'\b(POST|PUT|PATCH|DELETE)\b')
# TH-021: the levels a check's output may have (the same three as ASM-019 in assessment/engine.py), the evidence
# wording that means a check lists people, and the statement every restricted check's remediation must make.
OUTPUT_LEVELS = ('aggregate', 'organisation', 'restricted')
PERSON_EVIDENCE_RE = re.compile(
    r'(?i)(?<!no )\b(worker|employee|payee|delegator)s?\b[^.;]*?\bIDs?\b|\bIDs? of the failing (?:\w+ )*?(worker|employee)'
    r'|\bworker id pairs\b|\(restricted')
NO_PAY_ACTION = 'No pay is paused, held or changed on this finding alone.'


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load_tables(path=TABLES):
    import pyarrow.parquet as pq
    return set(pq.read_table(path, columns=['table_name']).column('table_name').to_pylist())


def load_operations(path=OPERATIONS):
    """{operation name: True when read_only} from the operations the map is built from (data/apis.parquet)."""
    import pyarrow.parquet as pq
    t = pq.read_table(path, columns=['name', 'read_only'])
    return {n: str(r).strip().lower() == 'true' for n, r in zip(t.column('name').to_pylist(), t.column('read_only').to_pylist())}


def load_persona_ids(catalogue, root=ROOT):
    ids = []
    for rel in catalogue.get('generated_from') or sorted(glob.glob(os.path.join(root, 'backlog', 'health', 'checks', '*.json'))):
        ids += [c['id'] for c in load_json(os.path.join(root, rel))]
    return ids


def version_key(v):
    return tuple(int(x) for x in v.split('.'))


def fingerprint(catalogue):
    """Hash of everything that defines the catalogue: the checks, the dropped list and the retired list.
    Key order and whitespace do not count; any other edit does."""
    body = {'checks': sorted(catalogue['checks'], key=lambda c: c['id']),
            'dropped': sorted(catalogue.get('dropped') or [], key=lambda c: c['id']),
            'retired': sorted(catalogue.get('retired') or [], key=lambda c: c['id'])}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def limit(limits, entry_id, key):
    return {e['id']: e for e in limits['entries']}[entry_id]['thresholds'][key]


# ---- rules: each returns a list of messages, empty when the rule holds ----

def check_ids(catalogue, lock=None):
    errs, seen = [], set()
    retired = catalogue.get('retired') or []
    for c in catalogue['checks']:
        m = ID_RE.match(str(c.get('id')))
        if not m:
            errs.append(f"ids: {c.get('id')!r} is not HC-<D|C|I>-NNN")
        elif PILLARS[m.group(1)] != c.get('pillar'):
            errs.append(f"ids: {c['id']} carries the letter for {PILLARS[m.group(1)]} but its pillar is {c.get('pillar')!r}")
        if c.get('id') in seen:
            errs.append(f"ids: {c['id']} appears twice")
        seen.add(c.get('id'))
    gone = set()
    for r in retired:
        rid = str(r.get('id'))
        if not ID_RE.match(rid):
            errs.append(f"ids: retired entry {r.get('id')!r} is not HC-<D|C|I>-NNN")
        if rid in seen:
            errs.append(f"ids: {rid} is both active and retired; a retired number is never reused")
        if rid in gone:
            errs.append(f"ids: {rid} is retired twice")
        gone.add(rid)
        if not str(r.get('reason') or '').strip() or not VERSION_RE.match(str(r.get('retired_in') or '')):
            errs.append(f"ids: retired entry {rid} needs a reason and retired_in (the catalogue version that retired it)")
    # Retirement is permanent: the lock remembers every retired id and the version that retired it.
    was_retired = dict((lock or {}).get('retired_ids') or {})
    for rid in sorted(was_retired):
        if rid in seen:
            errs.append(f"ids: {rid} was retired in {was_retired[rid]} and is active again; a retired id is never reissued, "
                        'so give the check the next free number')
        elif rid not in gone:
            errs.append(f"ids: {rid} was retired in {was_retired[rid]} but is no longer listed under \"retired\"")
    for r in retired:
        rid, rin = str(r.get('id')), str(r.get('retired_in') or '')
        if not VERSION_RE.match(rin):
            continue
        if rid in was_retired:
            if rin != was_retired[rid]:
                errs.append(f"ids: {rid} was retired in {was_retired[rid]}; its retired_in cannot change to {rin}")
        elif rin != str(catalogue.get('catalogue_version')):
            errs.append(f"ids: {rid} is newly retired, so its retired_in must be this catalogue_version "
                        f"({catalogue.get('catalogue_version')}), not {rin}")
    if lock:
        known = set(lock['ids'])
        for i in sorted(known - seen - gone):
            errs.append(f"ids: {i} was removed or renumbered; ids are stable, so move it to \"retired\" with a reason instead")
        top = {}
        for i in known:
            m = ID_RE.match(i)
            top[m.group(1)] = max(top.get(m.group(1), 0), int(m.group(2)))
        for i in sorted((seen | gone) - known):
            m = ID_RE.match(i)
            if m and int(m.group(2)) <= top.get(m.group(1), 0):
                errs.append(f"ids: new id {i} is not above the highest number already issued "
                            f"(HC-{m.group(1)}-{top[m.group(1)]:03d}); numbers are never reused or filled in")
    return errs


def check_personas(catalogue, persona_ids):
    errs = []
    merged = {}
    for c in list(catalogue['checks']) + list(catalogue.get('retired') or []):
        for s in c.get('source_checks') or []:
            merged.setdefault(s, []).append(c['id'])
    dropped = {}
    for d in catalogue.get('dropped') or []:
        dropped[d['id']] = d
        if not str(d.get('reason') or '').strip():
            errs.append(f"personas: dropped {d['id']} has no reason")
    known = set(persona_ids)
    if len(known) != len(persona_ids):
        errs.append('personas: a persona check id appears twice in the raw input')
    for i in sorted(known):
        if i in merged and i in dropped:
            errs.append(f"personas: {i} is both merged ({', '.join(merged[i])}) and dropped")
        elif i not in merged and i not in dropped:
            errs.append(f"personas: {i} is neither merged into a check (source_checks) nor listed under dropped")
    for i in sorted((set(merged) | set(dropped)) - known):
        errs.append(f"personas: {i} is cited by the catalogue but is not in the raw persona input")
    return errs


def check_tables(catalogue, tables):
    return [f"tables: {c['id']} names table {t!r}, which is not in data/tables.parquet"
            for c in catalogue['checks'] for t in c.get('tables') or [] if t not in tables]


def operation_tokens(text, operations, tables):
    """(named, unknown): operation names found in a query source, and tokens shaped like an operation
    (<service>_<verb>_...) that the operations list does not have."""
    services = {n.split('_' + v + '_')[0] for n in operations for v in ('get', 'put') if '_' + v + '_' in n}
    named, unknown = [], []
    for tok in dict.fromkeys(TOKEN_RE.findall(text or '')):
        if tok in operations:
            named.append(tok)
        elif tok not in tables and any(tok.startswith(s + '_') for s in services) \
                and re.search(r'_(get|put|submit|add|update|delete|cancel|import|assign|create|change|end|edit|manage|maintain|request|approve|launch|load)_', tok):
            unknown.append(tok)
    return named, unknown


def check_operations(catalogue, operations, tables=()):
    errs = []
    for c in catalogue['checks']:
        q = c.get('query') or {}
        if q.get('type') not in QUERY_TYPES:
            errs.append(f"operations: {c['id']} has query type {q.get('type')!r}, not one of {', '.join(QUERY_TYPES)}")
        text = ' '.join([str(q.get('source') or ''), str(q.get('logic') or '')])
        named, unknown = operation_tokens(text, operations, set(tables))
        for op in named:
            if not operations[op]:
                errs.append(f"operations: {c['id']} names {op}, which is not marked read_only in data/apis.parquet")
        for op in unknown:
            errs.append(f"operations: {c['id']} names {op}, which is not in data/apis.parquet")
        if q.get('type') == 'SOAP' and not named:
            errs.append(f"operations: {c['id']} is a SOAP check but names no operation from data/apis.parquet")
        if q.get('type') == 'REST' and REST_WRITE_RE.search(str(q.get('source') or '')):
            errs.append(f"operations: {c['id']} is a REST check whose source names a write method")
    return errs


def check_shape(catalogue, limits):
    errs, checks = [], catalogue['checks']
    n = len(checks)
    if not n:
        return ['shape: the catalogue has no checks']
    sev, cap = limit(limits, 'HG-SEV-TOP', 'severity'), limit(limits, 'HG-SEV-TOP', 'max_share')
    top = sum(1 for c in checks if c.get('severity') == sev)
    if top > cap * n:
        errs.append(f"shape: {top} of {n} checks are severity {sev} ({top / n:.1%}); the limit is {cap:.0%} (HG-SEV-TOP)")
    floor = limit(limits, 'HG-PILLAR-MIN', 'min_share')
    for p in PILLARS.values():
        k = sum(1 for c in checks if c.get('pillar') == p)
        if k < floor * n:
            errs.append(f"shape: pillar {p} has {k} of {n} checks ({k / n:.1%}); the floor is {floor:.0%} (HG-PILLAR-MIN)")
    for c in checks:
        if c.get('severity') not in (1, 2, 3, 4, 5):
            errs.append(f"shape: {c['id']} has severity {c.get('severity')!r}, not 1 to 5")
        if c.get('pillar') not in PILLARS.values():
            errs.append(f"shape: {c['id']} has pillar {c.get('pillar')!r}")
    return errs


def basis_errors(where, basis):
    errs = []
    if not isinstance(basis, dict):
        return [f"basis: {where} has no threshold_basis, so its threshold is uncited"]
    if basis.get('type') not in BASIS_TYPES:
        errs.append(f"basis: {where} has type {basis.get('type')!r}, not one of {', '.join(BASIS_TYPES)}")
    if not str(basis.get('citation') or '').strip():
        errs.append(f"basis: {where} has no citation")
    if not set(POPULATION_KEYS) <= set(basis.get('population') or {}):
        errs.append(f"basis: {where} does not record its population ({', '.join(POPULATION_KEYS)})")
    return errs


def check_basis(catalogue, limits):
    errs = []
    for c in catalogue['checks']:
        t = c.get('threshold') or {}
        if not all(str(t.get(k) or '').strip() for k in ('green', 'amber', 'red')):
            errs.append(f"basis: {c['id']} lacks a green, amber or red threshold")
        errs += basis_errors(c['id'], c.get('threshold_basis'))
    for e in limits.get('entries') or []:
        errs += basis_errors(f"governance.json {e.get('id')}", e)
        if not e.get('thresholds'):
            errs.append(f"basis: governance.json {e.get('id')} has no thresholds")
    return errs


def check_person(catalogue):
    """TH-021: a check that finds people says what counts as a legitimate reason and who may contact the person."""
    errs = []
    for c in catalogue['checks']:
        i, level = c['id'], c.get('output_level')
        if level not in OUTPUT_LEVELS:
            errs.append(f"person: {i} has output_level {level!r}, not one of {', '.join(OUTPUT_LEVELS)}")
            continue
        if level != 'restricted':
            if PERSON_EVIDENCE_RE.search(str(c.get('evidence') or '')):
                errs.append(f"person: {i}'s evidence lists people but its output_level is {level}, not restricted")
            if c.get('legitimate_reasons') is not None or c.get('remediation') is not None:
                errs.append(f"person: {i} has legitimate_reasons or remediation but is not restricted")
            continue
        reasons = c.get('legitimate_reasons')
        if not isinstance(reasons, list) or not reasons or not all(isinstance(r, str) and r.strip() for r in reasons):
            errs.append(f'person: {i} is restricted but has no legitimate_reasons list (cases that count as green)')
        rem = c.get('remediation')
        if not isinstance(rem, dict) or not str(rem.get('contact_role') or '').strip():
            errs.append(f'person: {i} is restricted but its remediation names no contact_role')
        elif NO_PAY_ACTION not in str(rem.get('note') or ''):
            errs.append(f"person: {i}'s remediation note does not say {NO_PAY_ACTION!r}")
    return errs


def check_version(catalogue, lock):
    v = str(catalogue.get('catalogue_version') or '')
    if not VERSION_RE.match(v):
        return [f"version: catalogue_version {v!r} is not dotted numbers such as 0.2"]
    if not lock:
        return ['version: backlog/health/catalogue_lock.json is missing; run pipeline/health_govern.py --accept']
    fp, errs = fingerprint(catalogue), []
    if fp != lock['fingerprint']:
        if version_key(v) <= version_key(lock['catalogue_version']):
            errs.append(f"version: the catalogue changed but catalogue_version is still {v} (lock: {lock['catalogue_version']}); "
                        'bump it so earlier runs are restated, then run pipeline/health_govern.py --accept')
        else:
            errs.append(f"version: catalogue {v} is not recorded in the lock; run pipeline/health_govern.py --accept and commit it")
    elif v != lock['catalogue_version']:
        errs.append(f"version: catalogue_version is {v} but the lock records the same content as {lock['catalogue_version']}; "
                    'a version names one catalogue, so change it back or change the catalogue')
    last = (lock.get('history') or [{}])[-1]
    if (last.get('catalogue_version'), last.get('fingerprint')) != (lock['catalogue_version'], lock['fingerprint']):
        errs.append('version: the lock does not end its history with its own version; write it with --accept, not by hand')
    return errs


def govern(catalogue, lock, limits, tables, operations, persona_ids, with_version=True):
    """Every problem, in rule order. with_version=False leaves out the lock comparison (used by --accept)."""
    errs = check_ids(catalogue, lock) + check_personas(catalogue, persona_ids) + check_tables(catalogue, tables) \
        + check_operations(catalogue, operations, tables) + check_shape(catalogue, limits) + check_basis(catalogue, limits) \
        + check_person(catalogue)
    return errs + (check_version(catalogue, lock) if with_version else [])


def accept(catalogue, lock):
    """The lock for this catalogue. Raises ValueError when the content changed without a higher version."""
    v, fp = catalogue['catalogue_version'], fingerprint(catalogue)
    if lock and fp == lock['fingerprint'] and v == lock['catalogue_version']:
        return lock
    errs = check_ids(catalogue, lock)
    if errs:
        raise ValueError('; '.join(errs))
    if lock and version_key(v) <= version_key(lock['catalogue_version']):
        raise ValueError(f"the catalogue changed but catalogue_version is still {v}; bump it above {lock['catalogue_version']} first")
    if lock and fp == lock['fingerprint']:
        raise ValueError(f"catalogue_version went to {v} but nothing in the catalogue changed")
    ids = sorted(set((lock or {}).get('ids', [])) | {c['id'] for c in catalogue['checks']}
                 | {r['id'] for r in catalogue.get('retired') or []})
    entry = {'catalogue_version': v, 'fingerprint': fp, 'checks': len(catalogue['checks']),
             'retired': len(catalogue.get('retired') or [])}
    return {'note': 'Written by pipeline/health_govern.py --accept (TH-016). Never edit by hand: it is what "ids are stable" '
                    'and "a change needs a version bump" are checked against.',
            'catalogue_version': v, 'fingerprint': fp, 'ids': ids,
            'retired_ids': dict(sorted({**((lock or {}).get('retired_ids') or {}),
                                        **{r['id']: r['retired_in'] for r in catalogue.get('retired') or []}}.items())),
            'history': list((lock or {}).get('history', [])) + [entry]}


def main(argv):
    catalogue, limits = load_json(CATALOGUE), load_json(LIMITS)
    lock = load_json(LOCK) if os.path.exists(LOCK) else None
    tables, operations = load_tables(), load_operations()
    doing_accept = '--accept' in argv[1:]
    errs = govern(catalogue, lock, limits, tables, operations, load_persona_ids(catalogue), with_version=not doing_accept)
    if not errs and doing_accept:
        try:
            new = accept(catalogue, lock)
        except ValueError as e:
            errs = [f'version: {e}']
        else:
            with open(LOCK, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(new, f, indent=1, ensure_ascii=False); f.write('\n')
    if errs:
        for e in errs:
            print('health_govern:', e, file=sys.stderr)
        sys.exit(f'health_govern: {len(errs)} problems in backlog/health/checks.json')
    n = len(catalogue['checks'])
    top = sum(1 for c in catalogue['checks'] if c['severity'] == 5)
    print(f"health_govern: catalogue {catalogue['catalogue_version']} ok, {n} checks, severity 5 {top / n:.1%}, "
          + ', '.join(f"{p} {sum(1 for c in catalogue['checks'] if c['pillar'] == p) / n:.1%}" for p in PILLARS.values()))


if __name__ == '__main__':
    main(sys.argv)
