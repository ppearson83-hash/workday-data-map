"""SEC-035: the raw Workday exports are not in the repository.

pipeline/source/SOURCES.json names each export with its sha256, size, export date and the first-stage outputs it
builds. The files themselves live in the project's private file store (pipeline-source/, see docs); only the
derived data/ files are public. pipeline/run.sh rebuilds the first stage (build.py, apis.py) only when
PIPELINE_SOURCE_DIR holds the exports, and checks them against these hashes first. Without them
every later stage runs from the committed first-stage outputs.

  python3 pipeline/sources.py clean            exit 1 when pipeline/source/ holds anything but SOURCES.json (dotfiles aside)
  python3 pipeline/sources.py check DIR        exit 0 when every export is in dir and matches; 3 when none is there;
                                             1 on a partial set or a hash mismatch
"""
import hashlib, json, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
REGISTER = os.path.join(ROOT, 'pipeline', 'source', 'SOURCES.json')


def load():
    return json.load(open(REGISTER))


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def extras():
    """Files in pipeline/source/ other than SOURCES.json; editor and OS dotfiles are ignored (and git-ignored)."""
    d = os.path.dirname(REGISTER)
    return sorted(n for n in os.listdir(d) if n != 'SOURCES.json' and not n.startswith('.'))


def require_clean():
    extra = extras()
    if extra:
        sys.exit(f'pipeline/source/ holds {extra}: only SOURCES.json belongs there (SEC-035). Keep raw exports in the '
                 'private store and point PIPELINE_SOURCE_DIR at it.')


def check(d):
    """'present', 'absent', or raise SystemExit with the problem."""
    meta = load()
    have = [n for n in meta if os.path.isfile(os.path.join(d, n))]
    if not have:
        return 'absent'
    if len(have) != len(meta):
        sys.exit(f'{d} has {sorted(have)} but not {sorted(set(meta) - set(have))}: put every export there or none')
    for n, m in meta.items():
        got = sha(os.path.join(d, n))
        if got != m['sha256']:
            sys.exit(f'{os.path.join(d, n)} is not the export SOURCES.json records (sha256 {got[:12]} != {m["sha256"][:12]}). '
                     'For a new export, update its sha256, bytes and export_date in pipeline/source/SOURCES.json in the same change.')
    return 'present'


if __name__ == '__main__':
    if len(sys.argv) == 2 and sys.argv[1] == 'clean':
        require_clean()
        sys.exit(0)
    if len(sys.argv) < 2 or sys.argv[1] != 'check':
        sys.exit(__doc__)
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    state = check(sys.argv[2])
    sys.exit(0 if state == 'present' else 3)
