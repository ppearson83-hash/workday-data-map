"""The apps layer (MAP-025): what has been built on Workday, linked to the operations it calls and the tables
those operations read or write.

A customer's apps (Extend and integration apps) are its own configuration, not Workday reference data, so the
real dataset never enters the repository or the public site (SEC-003). It is written to a private folder outside
the repository and served only by the local viewer (npm run local with APPS_LINKS set). The public site shows
invented sample apps from appmap/sample/ instead.

    # 1. list the apps a signed-in Workday Developer CLI can see (app list, info, versions, builds)
    python3 appmap/apps.py capture --out /mnt/project-files/apps/
    # 2. after `wdcli app download <id>` into <out>/source/<id>/, link each app to operations and tables
    python3 appmap/apps.py scan --out /mnt/project-files/apps/
    # the public sample (invented apps): rewrites appmap/sample_apps.json
    python3 appmap/apps.py sample

capture writes <out>/apps.json: one row per app (app_id, name, kind, version, build_date, capture_date,
source 'wdcli'). The row count equals `wdcli app list`. With wdcli missing or signed out it exits with a clear
message and writes nothing.

scan writes <out>/apps_links.json: the apps plus
  links       app_id, op (catalog operation, the key of data/apis.parquet), call (as written in the source),
              tables (from apis.parquet), file, line, source 'inferred', confidence (medium for a SOAP
              Service.Operation that names a catalog operation exactly, low for a REST path matched by name)
  unresolved  app_id, call, file, line: every operation reference that names no catalog operation

What counts as an operation reference: a SOAP call written Service.Operation or Service/Operation
(Human_Resources.Get_Workers), and a REST path /<service>/v<n>/<resource>[/...] with the HTTP method found
on the same line or the line before (GET when none is written). The wdcli output format is read as JSON when
wdcli gives JSON and as a plain table with a header row otherwise.
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys
import pyarrow.parquet as pq

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SAMPLE = os.path.join(ROOT, 'appmap', 'sample')
SAMPLE_OUT = os.path.join(ROOT, 'appmap', 'sample_apps.json')
SIGNED_OUT = re.compile(r'not (signed|logged) in|sign ?in|log ?in|unauthori[sz]ed|token (has )?expired|401', re.I)
FIELDS = ('app_id', 'name', 'kind', 'version', 'build_date')
SOURCE_EXT = ('.pmd', '.pod', '.amd', '.smd', '.json', '.yaml', '.yml', '.xml', '.xsl', '.js', '.ts', '.orchestration', '.wql', '.txt')


class CaptureError(Exception):
    pass


# ---------------------------------------------------------------- wdcli output
def parse_listing(text):
    """wdcli output as a list of dicts: JSON (a list, or an object holding one list) or a plain table."""
    text = (text or '').strip()
    if not text:
        return []
    if text[0] in '[{':
        d = json.loads(text)
        if isinstance(d, dict):
            lists = [v for v in d.values() if isinstance(v, list)]
            d = lists[0] if lists else [d]
        return [x for x in d if isinstance(x, dict)]
    lines = [l for l in text.splitlines() if l.strip() and not set(l.strip()) <= set('-=+| ')]
    head = re.split(r'\s{2,}|\t|\s*\|\s*', lines[0].strip().strip('|'))
    out = []
    for l in lines[1:]:
        cells = re.split(r'\s{2,}|\t|\s*\|\s*', l.strip().strip('|'))
        out.append(dict(zip(head, cells)))
    return out


def norm_key(k):
    return re.sub(r'[^a-z0-9]+', '_', str(k).lower()).strip('_')


def pick(d, *names):
    n = {norm_key(k): v for k, v in d.items()}
    for x in names:
        if n.get(x) not in (None, ''):
            return str(n[x])
    return ''


def latest(rows, *keys):
    """The newest row of a versions or builds listing, by its date or version field."""
    if not rows:
        return {}
    k = next((k for k in keys if any(pick(r, k) for r in rows)), None)
    return max(rows, key=lambda r: pick(r, k)) if k else rows[-1]


def run_wdcli(wdcli, *args):
    try:
        r = subprocess.run([wdcli, *args], capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        raise CaptureError(f'wdcli was not found ({wdcli}). Install the Workday Developer CLI and sign in, or pass --wdcli PATH.')
    except subprocess.TimeoutExpired:
        raise CaptureError(f'wdcli {" ".join(args)} did not answer within 120 seconds.')
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0:
        if SIGNED_OUT.search(out):
            raise CaptureError('wdcli is signed out. Run `wdcli login` (or your usual sign-in) and try again; nothing was written.')
        raise CaptureError(f'wdcli {" ".join(args)} failed (exit {r.returncode}): {out.strip()[:300]}')
    return r.stdout


def capture(wdcli, today=None):
    """One row per app from `wdcli app list`, with kind and version from info, versions and builds."""
    listing = parse_listing(run_wdcli(wdcli, 'app', 'list'))
    rows = []
    for a in listing:
        app_id = pick(a, 'id', 'app_id', 'app', 'reference_id', 'name')
        if not app_id:
            raise CaptureError(f'wdcli app list gave a row with no app id: {sorted(a)}')
        info = (parse_listing(run_wdcli(wdcli, 'app', 'info', app_id)) or [{}])[0]
        versions = parse_listing(run_wdcli(wdcli, 'app', 'versions', app_id))
        builds = parse_listing(run_wdcli(wdcli, 'app', 'builds', app_id))
        v, b = latest(versions, 'created', 'date', 'version'), latest(builds, 'build_date', 'created', 'date', 'finished')
        rows.append(dict(
            app_id=app_id,
            name=pick(info, 'name', 'display_name') or pick(a, 'name', 'display_name') or app_id,
            kind=pick(info, 'kind', 'type', 'app_type') or pick(a, 'kind', 'type', 'app_type') or 'unknown',
            version=pick(v, 'version', 'name') or pick(info, 'version') or pick(a, 'version'),
            build_date=pick(b, 'build_date', 'created', 'date', 'finished')[:10],
            capture_date=today or datetime.date.today().isoformat(),
            source='wdcli'))
    return sorted(rows, key=lambda r: r['app_id'])


# ---------------------------------------------------------------- source scan
SOAP = re.compile(r'\b([A-Z][A-Za-z0-9]*(?:_[A-Z0-9][A-Za-z0-9]*)*)[./]((?:Get|Put|Submit|Find|Hire|Terminate|Change|Create|Update|Import|Assign|Add|Cancel|Approve|Request|Move|Edit|Maintain|Manage|Start|End|Close|Remove|Delete)_[A-Za-z0-9_]+)\b')
REST = re.compile(r'/([a-z][a-zA-Z]*)/v\d+(?:\.\d+)?/((?:[A-Za-z0-9_\-{}<>%$.?=:]+/?)+)')
METHOD = re.compile(r'\b(GET|POST|PUT|PATCH|DELETE)\b')
REST_VERBS = {'GET': ('find', 'get'), 'POST': ('create', 'submit', 'post'), 'PUT': ('update', 'put'),
              'PATCH': ('update', 'patch', 'edit'), 'DELETE': ('delete', 'remove')}


def snake(s):
    return re.sub(r'[^a-z0-9]+', '_', re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s).lower()).strip('_')


def catalog():
    t = pq.read_table(os.path.join(ROOT, 'data', 'apis.parquet'), columns=['name', 'tables']).to_pylist()
    return {r['name']: sorted(r['tables'] or []) for r in t}


def resolve_soap(service, op, cat):
    n = f'{snake(service)}_{op.lower()}'
    return (n, 'medium') if n in cat else (None, None)


def resolve_rest(service, path, method, cat):
    segs = [s for s in path.split('?')[0].split('/') if s and not re.search(r'[{}<>%$]|^[0-9a-f-]{8,}$|\d', s)]
    # the catalog writes REST names both ways: find_absenceManagement_workers, get_..._time_off_details
    for words in ('_'.join([service] + segs), '_'.join([service] + [snake(x) for x in segs])):
        verbs = REST_VERBS.get(method, ('find', 'get'))
        if method == 'GET' and re.search(r'[{}<>%$]', path.rstrip('/').split('/')[-1]):
            verbs = ('get', 'find')  # a path that ends in an id reads one record
        for verb in verbs:
            n = f'{verb}_{words}'
            if n in cat:
                return n, 'low'
    return None, None


def scan_app(app_id, src, cat):
    links, unresolved = [], []
    for base, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            if not f.lower().endswith(SOURCE_EXT):
                continue
            p = os.path.join(base, f)
            rel = os.path.relpath(p, src).replace(os.sep, '/')
            try:
                lines = open(p, encoding='utf-8', errors='replace').read().splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                for m in SOAP.finditer(line):
                    call = f'{m.group(1)}.{m.group(2)}'
                    op, conf = resolve_soap(m.group(1), m.group(2), cat)
                    (links if op else unresolved).append(dict(app_id=app_id, call=call, file=rel, line=i, op=op, confidence=conf))
                for m in REST.finditer(line):
                    near = METHOD.findall(line) or (METHOD.findall(lines[i - 2]) if i > 1 else [])
                    method = near[0] if near else 'GET'
                    call = f'{method} {m.group(0)}'
                    op, conf = resolve_rest(m.group(1), m.group(2), method, cat)
                    (links if op else unresolved).append(dict(app_id=app_id, call=call, file=rel, line=i, op=op, confidence=conf))
    for l in links:
        l.update(tables=cat[l['op']], source='inferred')
    for u in unresolved:
        del u['op'], u['confidence']
    return links, unresolved


def scan(apps, source_dir):
    cat = catalog()
    links, unresolved = [], []
    for a in apps:
        src = os.path.join(source_dir, a['app_id'])
        if os.path.isdir(src):
            l, u = scan_app(a['app_id'], src, cat)
            links += l; unresolved += u
    return dict(apps=apps, links=links, unresolved=unresolved,
                tables=sorted({t for l in links for t in l['tables']}))


# ---------------------------------------------------------------- commands
def private_dir(out):
    out = os.path.abspath(out)
    if out == ROOT or out.startswith(ROOT + os.sep):
        sys.exit('The apps dataset is the owner\'s own configuration (SEC-003): write it outside the repository, '
                 'for example --out /mnt/project-files/apps/.')
    return out


def write_json(path, d):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=1, ensure_ascii=False); f.write('\n')
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('capture'); c.add_argument('--out', required=True); c.add_argument('--wdcli', default=shutil.which('wdcli') or 'wdcli')
    s = sub.add_parser('scan'); s.add_argument('--out', required=True)
    sub.add_parser('sample')
    a = ap.parse_args(argv)
    if a.cmd == 'capture':
        out = private_dir(a.out)
        try:
            rows = capture(a.wdcli)
        except CaptureError as e:
            sys.exit(str(e))
        os.makedirs(out, exist_ok=True)
        write_json(os.path.join(out, 'apps.json'), rows)
        print(f'{len(rows)} apps written to {out}/apps.json')
    elif a.cmd == 'scan':
        out = private_dir(a.out)
        apps = json.load(open(os.path.join(out, 'apps.json')))
        d = scan(apps, os.path.join(out, 'source'))
        write_json(os.path.join(out, 'apps_links.json'), d)
        print(f'{len(d["links"])} links to {len(d["tables"])} tables, {len(d["unresolved"])} unresolved, written to {out}/apps_links.json')
    else:
        apps = json.load(open(os.path.join(SAMPLE, 'apps.json')))
        d = dict(_comment='Invented sample apps (MAP-025). A customer\'s own apps stay private and are shown only by the local viewer.',
                 **scan(apps, os.path.join(SAMPLE, 'source')))
        write_json(SAMPLE_OUT, d)
        print(f'sample: {len(apps)} apps, {len(d["links"])} links, {len(d["unresolved"])} unresolved')


if __name__ == '__main__':
    main()
