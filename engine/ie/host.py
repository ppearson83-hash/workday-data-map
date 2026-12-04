"""Scheduled host for a built outbound integration (INT-020). Same generic runtime, plus what a schedule needs:
delivery with a credential from the secret store, a run log that holds counts and hashes only, and an exit code an
alert can hang on.

    python -m ie.host <integration folder> <raas.json> --deliver <target> --log <runlog.jsonl>
                      [--params params.yaml] [--synthetic] [--drop-invalid-synthetic-rows]

Steps: check the sign-off (INT-015; --synthetic runs are exempt and marked), render, validate against the supplier
spec, deliver, append one line to the run log. A file that fails validation is never delivered: the run stops with
exit 3, so a scheduled job fails and its alert fires.

Delivery targets (the credential is read from an environment variable that the scheduler fills from its secret
store; nothing is read from the repository):
    dir:<folder>                     a folder on the host, e.g. a mounted share (no credential)
    sftp://<user>@<host>[:port]/<dir>  key in INT_SFTP_KEY (OpenSSH private key text), loaded into a short-lived
                                     ssh-agent from stdin so it never touches disk; host key in INT_SFTP_KNOWN_HOSTS
                                     (known_hosts lines), required: an unknown host is refused, never trusted
    https://<host>/<path>            bearer token in INT_HTTPS_TOKEN, file sent as the POST body

The run log line names the integration, the run, status, row and issue counts, the issue field names, byte size and
SHA-256 of the file, the mapping hash and map version, the target's scheme and the timing. It never holds a value
from the extract, the target's host or path, or an error message that could quote one.

--state <folder> (INT-005): a true delta for a spec with a delta block. The last delivered run's snapshot is kept in
<folder>/<integration>.json and only adds, changes and the spec's leaver records are sent; the folder must be outside
any git checkout (ie/delta.py, engine/host/README.md).

--control <control.json> --runs <folder> [--reissue-by NAME --reissue-reason TEXT] (INT-017): required for a money
file (a spec with a money block). The file is delivered only when its record count and amount totals equal the source's
figures and the period has no released run; the run record (with the totals) goes to the runs folder, which must be
outside any git checkout. The run log gets the run id and whether the figures tied, never an amount.

--drop-invalid-synthetic-rows (only with --synthetic): the engine's synthetic extracts deliberately carry edge cases,
including a blank mandatory field, so the validator has something to catch. A reference run that should succeed
drops the entries whose rows fail validation and records how many it dropped. A real extract never gets this.
"""
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request
import yaml
from . import delta, money, runtime, signoff, validate

EXIT_REFUSED, EXIT_INVALID, EXIT_DELIVERY = 2, 3, 4


class RunError(Exception):
    """A failure whose message is fixed text, safe for a public log."""
    def __init__(self, status, message, code):
        super().__init__(message)
        self.status, self.code = status, code


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def load(folder):
    spec = yaml.safe_load(open(os.path.join(folder, 'spec.yaml')))
    mapping = yaml.safe_load(open(os.path.join(folder, 'out', 'mapping.yaml')))
    build = os.path.join(folder, 'out', 'build', 'integration.yaml')
    integ = yaml.safe_load(open(build)) if os.path.exists(build) else {}
    return spec, mapping, integ


def file_name(integ, spec, params, now, seq=1):
    """The supplier's file name from the build's pattern: {param}, {date:YYYYMMDD}, {seq}. A part the pattern names but the
    launch parameters do not give is refused, never guessed."""
    pat = ((integ.get('output') or {}).get('file_name_pattern') or (integ.get('transport') or {}).get('file_name_pattern')
           or spec['spec_id'] + '_{date:YYYYMMDD}_{seq}.' + {'csv': 'csv', 'fixed': 'txt', 'json': 'json', 'xml': 'xml'}[spec['format']['type']])

    def part(m):
        k = m.group(1)
        if k.startswith('date:'):
            fmt = k[5:].replace('YYYY', '%Y').replace('MM', '%m').replace('DD', '%d').replace('HH', '%H').replace('mm', '%M')
            return now.strftime(fmt)
        if k == 'seq':
            return str(seq)
        if params.get(k) in (None, ''):
            raise RunError('refused', f'the file name pattern needs the launch parameter {k}', EXIT_REFUSED)
        return str(params[k])
    name = re.sub(r'\{([^}]+)\}', part, pat)
    return re.sub(r'[^A-Za-z0-9_.-]', '_', name)


def render_checked(spec, mapping, entries, params, drop_invalid=False):
    """(text, validation report, entries dropped, entries sent). Dropping re-renders without each failing detail row's entry."""
    text = runtime.render(spec, mapping, entries, params)
    rep = validate.merge(validate.validate(spec, text), validate.fixed_values(spec, mapping, entries, params))
    dropped = 0
    if drop_invalid and rep['status'] == 'fail':
        # issue rows count from 1 after any title row: header records first, then one detail row per entry
        nh = len(runtime.layout(spec)[0])
        bad_entries = {i['row'] - 1 - nh for i in rep['issues'] if i['row'] > 0}
        if any(r < 0 or r >= len(entries) for r in bad_entries) or any(i['row'] == 0 for i in rep['issues']):
            return text, rep, 0, entries   # a file-level, header or trailer problem: dropping rows cannot fix it
        keep = [e for i, e in enumerate(entries) if i not in bad_entries]
        dropped = len(entries) - len(keep)
        text = runtime.render(spec, mapping, keep, params)
        rep = validate.merge(validate.validate(spec, text), validate.fixed_values(spec, mapping, keep, params))
    return text, rep, dropped, (keep if dropped else entries)


# ---------- delivery ----------

def deliver(target, name, data, env=None):
    env = os.environ if env is None else env
    if target.startswith('dir:'):
        d = target[4:]
        os.makedirs(d, exist_ok=True)
        if os.path.exists(os.path.join(d, name)):
            raise RunError('delivery_failed', 'a file of that name is already there and was not replaced: raise --seq', EXIT_DELIVERY)
        tmp = os.path.join(d, '.' + name + '.part')
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, os.path.join(d, name))   # the supplier never sees a half-written file
        return 'dir'
    if target.startswith('sftp://'):
        return _sftp(target, name, data, env)
    if target.startswith('https://'):
        return _https(target, name, data, env)
    raise RunError('refused', 'unknown delivery target: use dir:, sftp:// or https://', EXIT_REFUSED)


def _sftp(target, name, data, env):
    m = re.fullmatch(r'sftp://([A-Za-z0-9][A-Za-z0-9_.-]*)@([A-Za-z0-9][A-Za-z0-9_.-]*)(?::(\d+))?(/[A-Za-z0-9_./-]*)?', target)
    if not m:
        raise RunError('refused', 'the sftp target must be sftp://user@host[:port]/folder', EXIT_REFUSED)
    user, host, port, folder = m.group(1), m.group(2), m.group(3) or '22', m.group(4) or '/'
    key, known = env.get('INT_SFTP_KEY', ''), env.get('INT_SFTP_KNOWN_HOSTS', '')
    if not key.strip():
        raise RunError('no_credential', 'INT_SFTP_KEY is not set: the scheduler must fill it from its secret store', EXIT_DELIVERY)
    if not known.strip():
        raise RunError('no_credential', 'INT_SFTP_KNOWN_HOSTS is not set: an unknown host key is never trusted', EXIT_DELIVERY)
    work = tempfile.mkdtemp(prefix='ie-sftp-')
    os.chmod(work, 0o700)
    agent_env = None
    try:
        open(os.path.join(work, 'known_hosts'), 'w').write(known if known.endswith('\n') else known + '\n')
        src = os.path.join(work, name)
        with open(src, 'wb') as f:
            f.write(data)
        out = subprocess.run(['ssh-agent', '-s', '-a', os.path.join(work, 'agent.sock')], capture_output=True, text=True, check=True).stdout
        base = {k: v for k, v in os.environ.items() if not k.startswith('INT_')}   # children never get the credentials
        agent_env = {**base, **dict(re.findall(r'(SSH_AUTH_SOCK|SSH_AGENT_PID)=([^;]+);', out))}
        k = key if key.endswith('\n') else key + '\n'
        if subprocess.run(['ssh-add', '-q', '-'], input=k.encode(), env=agent_env, capture_output=True).returncode:
            raise RunError('no_credential', 'INT_SFTP_KEY could not be loaded as an OpenSSH private key', EXIT_DELIVERY)
        # refuse to replace a file the supplier has not collected yet: 'ls' of the name must fail first
        if subprocess.run(['sftp', '-b', '-', '-P', port, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                           '-o', f'UserKnownHostsFile={os.path.join(work, "known_hosts")}', '-o', 'GlobalKnownHostsFile=/dev/null',
                           '-o', 'ConnectTimeout=20', '--', f'{user}@{host}'], input=f'ls {folder}/{name}\n'.encode(),
                          env=agent_env, capture_output=True, timeout=120).returncode == 0:
            raise RunError('delivery_failed', 'a file of that name is already there and was not replaced: raise --seq', EXIT_DELIVERY)
        batch = f'cd {folder}\nput "{src}" .{name}.part\nrename .{name}.part {name}\n'
        r = subprocess.run(['sftp', '-b', '-', '-P', port, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                            '-o', f'UserKnownHostsFile={os.path.join(work, "known_hosts")}', '-o', 'GlobalKnownHostsFile=/dev/null',
                            '-o', 'ConnectTimeout=20', '--', f'{user}@{host}'],
                           input=batch.encode(), env=agent_env, capture_output=True, timeout=300)
        if r.returncode:
            raise RunError('delivery_failed', 'sftp upload failed (see the scheduler log of the sftp step on the host)', EXIT_DELIVERY)
        return 'sftp'
    finally:
        if agent_env and agent_env.get('SSH_AGENT_PID'):
            subprocess.run(['ssh-agent', '-k'], env=agent_env, capture_output=True)
        shutil.rmtree(work, ignore_errors=True)


def _https(target, name, data, env):
    token = env.get('INT_HTTPS_TOKEN', '')
    if not token.strip():
        raise RunError('no_credential', 'INT_HTTPS_TOKEN is not set: the scheduler must fill it from its secret store', EXIT_DELIVERY)
    req = urllib.request.Request(target, data=data, method='POST', headers={
        'Authorization': f'Bearer {token.strip()}', 'Content-Type': 'application/octet-stream', 'X-File-Name': name})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):   # a redirect would carry the token on and drop the body
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=120) as r:
            if not 200 <= r.status < 300:
                raise RunError('delivery_failed', f'https delivery answered {r.status}', EXIT_DELIVERY)
    except RunError:
        raise
    except Exception as e:   # the message may echo the URL; keep only the class
        raise RunError('delivery_failed', f'https delivery failed ({type(e).__name__})', EXIT_DELIVERY)
    return 'https'


# ---------- one run ----------

class _NothingToSend(Exception):
    """A delta run with no adds, changes or leavers: nothing is delivered and the snapshot stays as it is."""


def run(folder, extract, target, log_path, params_path=None, synthetic=False, drop_invalid=False, now=None, env=None, seq=1,
        state=None, allow_mass_leavers=False, control=None, runs=None, reissue=None):
    started = time.monotonic()
    now = now or datetime.datetime.now(datetime.timezone.utc)
    integration = os.path.basename(os.path.normpath(folder))
    entry = {'integration': integration, 'run': os.environ.get('GITHUB_RUN_ID') or now.strftime('%Y%m%dT%H%M%SZ'),
             'started': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'synthetic': bool(synthetic),
             'target': target.split(':', 1)[0] if ':' in target else 'unknown'}
    code = 0
    try:
        if drop_invalid and not synthetic:
            raise RunError('refused', '--drop-invalid-synthetic-rows is only for synthetic runs', EXIT_REFUSED)
        if drop_invalid and state is not None:
            raise RunError('refused', '--drop-invalid-synthetic-rows cannot be used with --state: a dropped row would count as sent', EXIT_REFUSED)
        spec, mapping, integ = load(folder)
        entry['map_version'] = (mapping.get('map') or {}).get('map_version')
        entry['mapping_sha256'] = signoff.mapping_sha256(mapping, spec)   # the hash a sign-off names
        sample = os.path.realpath(os.path.join(folder, 'out', 'test', 'raas_sample.json'))
        if synthetic and os.path.realpath(extract) != sample:
            raise RunError('refused', '--synthetic runs only on the engine\'s own out/test/raas_sample.json', EXIT_REFUSED)
        if not synthetic:
            probs = signoff.check(mapping, signoff.load(folder), spec, folder)
            if probs:
                raise RunError('refused', f'sign-off not valid ({len(probs)} problems): run python -m ie signoff', EXIT_REFUSED)
        raw = open(extract, 'rb').read()
        entry['extract_sha256'] = sha256(raw)
        data = json.loads(raw)
        entries = data.get('Report_Entry', data) if isinstance(data, dict) else data
        entry['extract_entries'] = len(entries)
        params = yaml.safe_load(open(params_path)) if params_path else {}
        entry['mode'] = 'delta' if state is not None else 'full'
        snap_path = new_snap = None
        if state is not None:
            try:
                if not str(state).strip():
                    raise delta.DeltaError('--state is empty: name a folder outside any git checkout')
                snap_path = delta.state_file(state, integration)
                cfg = delta.config(spec, mapping)
                entries, new_snap, counts = delta.plan(spec, mapping, entries, params or {},
                                                       delta.load(snap_path, spec['spec_id'], cfg['key'], cfg['keep']),
                                                       allow_mass_leavers=allow_mass_leavers)
                delta.check_writable(snap_path)
            except delta.DeltaError as e:
                raise RunError('refused', str(e), EXIT_REFUSED)
            entry.update(counts)
            if not entries:
                entry.update({'status': 'no_changes', 'rows': 0})
                raise _NothingToSend()
        text, rep, dropped, entries = render_checked(spec, mapping, entries, params or {}, drop_invalid)
        body = text.encode('utf-8')
        entry.update({'rows': rep.get('records'), 'validation': rep['status'], 'issues': len(rep.get('issues', [])),
                      'issue_fields': sorted({i['field'] for i in rep.get('issues', [])}), 'dropped_synthetic_entries': dropped,
                      'bytes': len(body), 'output_sha256': sha256(body)})
        if rep['status'] != 'pass':   # 'not_checked' (no validator for the format yet) is refused too
            raise RunError('invalid', f'the file was not delivered: validation {rep["status"]}', EXIT_INVALID)
        if spec.get('money'):   # INT-017: tie to the source and refuse a second file for the period
            try:
                if not (control and runs):
                    raise money.MoneyRefused('a money file needs --control and --runs')
                rec = money.release(spec, mapping, entries, params or {}, money.read_control(control, spec), runs, reissue,
                                    entry['mapping_sha256'], synthetic=synthetic)
            except money.MoneyRefused as e:
                raise RunError('refused', str(e), EXIT_REFUSED)
            entry['money'] = {'run_id': rec['run_id'], 'status': rec['status'], 'reissue': bool(rec.get('reissue'))}
            if rec['status'] != 'cleared':
                raise RunError('refused', f"money run {rec['run_id']} refused ({len(rec['reasons'])} reasons in its run record): not delivered", EXIT_INVALID)
        name = file_name(integ, spec, params or {}, now, seq)
        entry['file_name'] = name if synthetic else None   # a real name can carry an employer id
        entry['delivered_by'] = deliver(target, name, body, env)
        if spec.get('money'):   # a failed delivery leaves the run cleared, not released, so a plain retry is allowed
            money.released(runs, rec, f"host:{entry['target']}")
            entry['money']['status'] = 'released'
        if snap_path:
            delta.save(snap_path, new_snap)   # only after the supplier has the file, so a failed delivery is resent
        entry['status'] = 'ok'
    except _NothingToSend:
        pass
    except RunError as e:
        entry.update({'status': e.status, 'error': str(e)})
        code = e.code
    except Exception as e:   # unexpected: class only, the message could quote data
        entry.update({'status': 'error', 'error': f'unexpected {type(e).__name__}'})
        code = 1
    entry['seconds'] = round(time.monotonic() - started, 3)
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with open(log_path, 'a') as f:
        f.write(json.dumps(entry, sort_keys=True) + '\n')
    return code, entry


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m ie.host')
    ap.add_argument('folder')
    ap.add_argument('extract')
    ap.add_argument('--deliver', required=True)
    ap.add_argument('--log', required=True)
    ap.add_argument('--params')
    ap.add_argument('--synthetic', action='store_true')
    ap.add_argument('--drop-invalid-synthetic-rows', action='store_true')
    ap.add_argument('--seq', type=int, default=1, help="the file name's {seq}: raise it for a second file on the same day")
    ap.add_argument('--state', help='folder for the last run\'s snapshot (INT-005): send only adds, changes and leavers. '
                                    'Must be outside any git checkout; see engine/host/README.md')
    ap.add_argument('--allow-mass-leavers', action='store_true',
                    help='send leavers even when more than half of the last run has gone (a short extract is refused otherwise)')
    ap.add_argument('--control', help='INT-017: the source figures a money file must tie to (JSON)')
    ap.add_argument('--runs', help='INT-017: run records folder, outside any git checkout')
    ap.add_argument('--reissue-by')
    ap.add_argument('--reissue-reason')
    a = ap.parse_args(argv)
    if a.synthetic:
        print('SYNTHETIC RUN: exempt from sign-off (INT-015); not for real data', file=sys.stderr)
    code, entry = run(a.folder, a.extract, a.deliver, a.log, a.params, a.synthetic, a.drop_invalid_synthetic_rows, seq=a.seq,
                      state=a.state, allow_mass_leavers=a.allow_mass_leavers, control=a.control, runs=a.runs,
                      reissue={'by': a.reissue_by, 'reason': a.reissue_reason} if (a.reissue_by or a.reissue_reason) else None)
    print(json.dumps(entry, sort_keys=True))
    return code


if __name__ == '__main__':
    sys.exit(main())
