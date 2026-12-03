"""Decide which CI suites a pull request runs, and whether it must be fresh with main (.github/ci/suites.json).

    python3 .github/scripts/ci_plan.py plan BASE HEAD     # writes suite=true|false lines (GITHUB_OUTPUT format)
    python3 .github/scripts/ci_plan.py plan --all         # every suite (manual runs, merge queue)
    python3 .github/scripts/ci_plan.py fresh BASE HEAD [--status]
                                     # exit 1 when HEAD touches a fresh path and lacks origin/main; --status also
                                     # posts the result as commit status `fresh` on HEAD (GH_TOKEN, REPO)
    python3 .github/scripts/ci_plan.py moved MAIN_SHA     # main-moved.yml: mark open PRs that fell behind
    python3 .github/scripts/ci_plan.py test               # self-test of the pattern matcher

Standard library only. Pattern rules match GitHub's on.<event>.paths filter: ** crosses folders, * and ? do not,
a leading ! excludes, and the last pattern that matches a file decides.
"""
import functools, json, os, re, subprocess, sys, urllib.request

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


BEHIND = 'Changes shared or generated files and is behind main: merge main in and push'


def api(path, body=None):
    req = urllib.request.Request('https://api.github.com' + path, method='POST' if body else 'GET',
                                 data=json.dumps(body).encode() if body else None,
                                 headers={'Authorization': f'Bearer {os.environ["GH_TOKEN"]}',
                                          'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def post_status(sha, state, description):
    api(f'/repos/{os.environ["REPO"]}/statuses/{sha}',
        dict(state=state, context='fresh', description=description[:140],
             target_url=f'https://github.com/{os.environ["REPO"]}/blob/main/.github/CI_GATE.md#branch-protection'))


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
        base, head = argv[1], argv[2]
        shared = sorted(f for f in changed(base, head) if matches(CFG['fresh_paths'], f))
        if not shared:
            ok, msg = True, 'No shared or generated files changed'
        else:
            # Only main's shared or generated changes since the branch point matter: a docs, backlog or code-only
            # merge to main leaves the pull request fresh (main moves every few minutes; most of it is not data).
            missing = sorted(f for f in changed(head, 'origin/main') if matches(CFG['fresh_paths'], f))
            if not missing:
                ok, msg = True, f'{len(shared)} shared or generated file(s); main has no shared or generated changes the branch lacks'
            else:
                ok, msg = False, BEHIND
                print(f'::error title=Branch is behind main::This pull request changes shared or generated files '
                      f'({", ".join(shared[:6])}{" ..." if len(shared) > 6 else ""}) and main has since changed '
                      f'{", ".join(missing[:6])}{" ..." if len(missing) > 6 else ""}. '
                      f'Merge main into the branch (rebuild with pipeline/run.sh if data/ conflicts) and push; the gate reruns.')
        print(msg)
        if '--status' in argv:
            post_status(head, 'success' if ok else 'failure', msg)
        return 0 if ok else 1
    if argv[:1] == ['moved']:
        main_sha, marked = argv[1], 0
        for pr in api(f'/repos/{os.environ["REPO"]}/pulls?state=open&base=main&per_page=100'):
            files = [f['filename'] for f in api(f'/repos/{os.environ["REPO"]}/pulls/{pr["number"]}/files?per_page=100')]
            if not any(matches(CFG['fresh_paths'], f) for f in files):
                continue
            # head...main: what main changed since the branch point (the compare API lists up to 300 files)
            cmp = api(f'/repos/{os.environ["REPO"]}/compare/{pr["head"]["sha"]}...{main_sha}')
            main_files = [f['filename'] for f in cmp.get('files', [])]
            if cmp['ahead_by'] > 0 and (len(main_files) >= 300 or any(matches(CFG['fresh_paths'], f) for f in main_files)):
                post_status(pr['head']['sha'], 'failure', BEHIND); marked += 1
                print(f'#{pr["number"]}: main changed shared or generated files it lacks, fresh set to failure')
        print(f'{marked} pull request(s) marked behind main.')
        return 0
    print(__doc__); return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
