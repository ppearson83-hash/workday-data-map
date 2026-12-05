"""Split database test files into parallel CI shards (CI-007).

    python3 .github/scripts/test_shards.py SHARDS INDEX DIR [DIR ...]   # print INDEX's files (1-based), one per line
    python3 .github/scripts/test_shards.py --check SHARDS DIR [DIR ...]  # every file in exactly one shard (exit 1 if not)
    python3 .github/scripts/test_shards.py --show SHARDS DIR [DIR ...]   # each shard's files and expected seconds
    python3 .github/scripts/test_shards.py --ignore SHARDS INDEX DIR ... # --ignore=FILE for every file NOT in INDEX
                                    # (PYTEST_ADDOPTS for a script that names whole folders, e.g. upgrade_check.sh)

Files are test_*.py and *_test.py anywhere under each DIR, as pytest collects them by default. Each is
weighed by .github/ci/test_weights.json (seconds measured on a runner; a file not listed weighs DEFAULT) and handed,
heaviest first, to the lightest shard so far. The split depends only on the file list and the weights, so every
shard computes the same partition by itself. Standard library only.
"""
import glob, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEIGHTS = os.path.join(ROOT, '.github', 'ci', 'test_weights.json')
DEFAULT = 15.0


def files(dirs):
    out = []
    for d in dirs:
        # pytest's default collection: test_*.py and *_test.py, in sub-folders too.
        found = sorted(set(glob.glob(os.path.join(d, '**', 'test_*.py'), recursive=True))
                       | set(glob.glob(os.path.join(d, '**', '*_test.py'), recursive=True)))
        if not found:
            sys.exit(f'no test files in {d}')
        out += [os.path.normpath(f) for f in found]
    return out


def split(n, paths):
    weights = json.load(open(WEIGHTS, encoding='utf-8')).get('seconds', {})
    shards = [[0.0, []] for _ in range(n)]
    for p in sorted(paths, key=lambda p: (-weights.get(p, DEFAULT), p)):
        s = min(range(n), key=lambda i: (shards[i][0], i))
        shards[s][0] += weights.get(p, DEFAULT)
        shards[s][1].append(p)
    return shards


def main(argv):
    mode = argv.pop(0) if argv and argv[0].startswith('--') else None
    n = int(argv.pop(0))
    if n < 1:
        sys.exit('SHARDS must be at least 1')
    if mode in (None, '--ignore'):
        i = int(argv.pop(0))
        if not 1 <= i <= n:
            sys.exit(f'INDEX must be between 1 and {n}')
    paths = files(argv)
    shards = split(n, paths)
    if any(not ps for _, ps in shards):
        # An empty list would make `pytest $(...)` collect the whole repository instead of nothing.
        sys.exit(f'{n} shards for {len(paths)} files leaves a shard empty')
    if mode == '--check':
        got = sorted(p for _, ps in shards for p in ps)
        if got != sorted(paths) or len(set(got)) != len(got):
            sys.exit('shards do not cover every test file exactly once')
        print(f'{len(paths)} files in {n} shards, each exactly once')
    elif mode == '--show':
        for k, (w, ps) in enumerate(shards, 1):
            print(f'shard {k}: ~{w:.0f}s, {len(ps)} files')
            for p in ps:
                print(f'  {p}')
    elif mode is None:
        print('\n'.join(sorted(shards[i - 1][1])))
    elif mode == '--ignore':
        mine = set(shards[i - 1][1])
        print(' '.join(f'--ignore={p}' for p in sorted(paths) if p not in mine))
    else:
        sys.exit(f'unknown option {mode}')


if __name__ == '__main__':
    main(sys.argv[1:])
