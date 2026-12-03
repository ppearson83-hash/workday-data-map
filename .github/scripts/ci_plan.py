"""Decide which CI suites a pull request runs, and whether it must be fresh with main (.github/ci/suites.json).

    python3 .github/scripts/ci_plan.py plan BASE HEAD     # writes suite=true|false lines (GITHUB_OUTPUT format)
    python3 .github/scripts/ci_plan.py plan --all         # every suite (manual runs, merge queue)
    python3 .github/scripts/ci_plan.py fresh BASE HEAD    # exit 1 when HEAD touches a fresh path and lacks origin/main
    python3 .github/scripts/ci_plan.py test               # self-test of the pattern matcher

Standard library only. Pattern rules match GitHub's on.<event>.paths filter: ** crosses folders, * and ? do not,
a leading ! excludes, and the last pattern that matches a file decides.
"""
import functools, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CFG = json.load(open(os.path.join(ROOT, '.github', 'ci', 'suites.json'), encoding='utf-8'))


@functools.lru_cache(maxsize=None)
def _rx(pattern):
    out, i = '', 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out += '(?:.*/)?'; i += 3
        elif pattern.startswith('**', i):
            out += '.*'; i += 2
        elif pattern[i] == '*':
            out += '[^/]*'; i += 1
        elif pattern[i] == '?':
            out += '[^/]'; i += 1
        else:
            out += re.escape(pattern[i]); i += 1
    return re.compile(out + r'\Z')


def matches(patterns, path):
    hit = False
    for p in patterns:
        neg = p.startswith('!')
        if _rx(p[1:] if neg else p).match(path):
            hit = not neg
    return hit


def changed(base, head):
    out = subprocess.run(['git', 'diff', '--name-only', '--no-renames', f'{base}...{head}'], cwd=ROOT,
                         check=True, capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if f]


def plan(files):
    run_all = files is None or any(f in CFG['always_all'] for f in files)
    return {s: run_all or any(matches(p, f) for f in files) for s, p in CFG['suites'].items()}


def git_ok(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True).returncode == 0


def main(argv):
    if argv[:1] == ['test']:
        assert matches(['**'], 'a/b.py') and matches(['docs/**'], 'docs/x/y.md') and not matches(['docs/**'], 'docsx/a')
        assert not matches(['**', '!docs/**'], 'docs/a.md') and matches(['**', '!backlog/**', 'backlog/tools/**'], 'backlog/tools/x.py')
        assert matches(['blueprint/*/schema.sql'], 'blueprint/hr/schema.sql') and not matches(['blueprint/*/schema.sql'], 'blueprint/hr/x/schema.sql')
        assert matches(['opmodel/*.json'], 'opmodel/teams.json') and not matches(['BACKLOG.md'], 'x/BACKLOG.md')
        print('ok'); return 0
    if argv[:1] == ['plan']:
        files = None if argv[1:] == ['--all'] else changed(argv[1], argv[2])
        result = plan(files)
        print(f'Changed files: {"all (full run)" if files is None else len(files)}', file=sys.stderr)
        for s, on in result.items():
            print(f'  {s:18} {"run" if on else "skip"}', file=sys.stderr)
        print('\n'.join(f'{s}={str(on).lower()}' for s, on in result.items()))
        return 0
    if argv[:1] == ['fresh']:
        files = changed(argv[1], argv[2])
        shared = sorted(f for f in files if matches(CFG['fresh_paths'], f))
        if not shared:
            print('No shared or generated paths changed: no need to contain the latest main.'); return 0
        if git_ok('merge-base', '--is-ancestor', 'origin/main', argv[2]):
            print(f'{len(shared)} shared or generated file(s) changed, and the branch contains the latest main.'); return 0
        print(f'::error title=Branch is behind main::This pull request changes shared or generated files '
              f'({", ".join(shared[:6])}{" ..." if len(shared) > 6 else ""}) and does not contain the latest main. '
              f'Merge main into the branch (rebuild with pipeline/run.sh if data/ conflicts) and push; the gate reruns.')
        return 1
    print(__doc__); return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
