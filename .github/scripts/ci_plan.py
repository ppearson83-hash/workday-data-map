"""Decide which CI suites a pull request runs, and whether it must be fresh with main (.github/ci/suites.json).

    python3 .github/scripts/ci_plan.py plan BASE HEAD     # writes suite=true|false lines (GITHUB_OUTPUT format)
    python3 .github/scripts/ci_plan.py plan --all         # every suite (manual runs, merge queue)
    python3 .github/scripts/ci_plan.py fresh BASE HEAD [--status]
                                     # exit 1 when HEAD touches a fresh path and lacks origin/main; --status also
                                     # posts the result as commit status `fresh` on HEAD (GH_TOKEN, REPO)
    python3 .github/scripts/ci_plan.py moved MAIN_SHA     # main-moved.yml: mark open PRs that fell behind
    python3 .github/scripts/ci_plan.py queue              # refresh.yml: pick the one data PR to bring up to main
    python3 .github/scripts/ci_plan.py outside-generated  # paths on stdin that are not generated files (exit 1 if any)
    python3 .github/scripts/ci_plan.py test               # self-test of the pattern matcher

Standard library only. Pattern rules match GitHub's on.<event>.paths filter: ** crosses folders, * and ? do not,
a leading ! excludes, and the last pattern that matches a file decides.
"""
import functools, json, os, re, subprocess, sys, urllib.error, urllib.request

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


def api(path, body=None, method=None):
    req = urllib.request.Request('https://api.github.com' + path, method=method or ('POST' if body else 'GET'),
                                 data=json.dumps(body).encode() if body else None,
                                 headers={'Authorization': f'Bearer {os.environ["GH_TOKEN"]}',
                                          'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def post_status(sha, state, description):
    api(f'/repos/{os.environ["REPO"]}/statuses/{sha}',
        dict(state=state, context='fresh', description=description[:140],
             target_url=f'https://github.com/{os.environ["REPO"]}/blob/main/.github/CI_GATE.md#branch-protection'))


LABEL = 'automerge'


def paged(path):
    """Every item of a list endpoint (100 a page)."""
    out, page = [], 1
    while True:
        items = api(f'{path}{"&" if "?" in path else "?"}per_page=100&page={page}')
        out += items
        if len(items) < 100:
            return out
        page += 1


def pr_state(repo, pr):
    """'red', 'stale' or 'in flight' for a labelled pull request that changes shared or generated files."""
    sha = pr['head']['sha']
    fresh = next((x['state'] for x in api(f'/repos/{repo}/commits/{sha}/statuses?per_page=100')
                  if x['context'] == 'fresh'), None)
    runs = sorted(api(f'/repos/{repo}/commits/{sha}/check-runs?check_name=ci-gate&per_page=100')['check_runs'],
                  key=lambda r: r.get('started_at') or '')
    gate = runs[-1]['conclusion'] if runs and runs[-1]['status'] == 'completed' else None
    if fresh == 'failure':
        return 'stale'
    if gate in ('failure', 'timed_out', 'cancelled'):
        return 'red'      # includes CI that failed before it could post `fresh` (e.g. duplicate migration numbers)
    return 'in flight'    # fresh and checking, green and waiting for auto-merge, or not checked yet


def leave_queue(repo, pr, why):
    """Take a pull request out of the queue: label off, auto-merge off (a label removed with the workflow token starts
    no automerge.yml run, so its auto-merge would stay armed), and a comment."""
    res = api('/graphql', {'query': 'mutation($id: ID!) { disablePullRequestAutoMerge(input: {pullRequestId: $id}) { clientMutationId } }',
                           'variables': {'id': pr['node_id']}})
    if res and res.get('errors') and not any('not enabled' in e.get('message', '').lower() for e in res['errors']):
        print(f'::warning title=refresh::Could not turn auto-merge off on #{pr["number"]}: {res["errors"]}', file=sys.stderr)
    try:
        api(f'/repos/{repo}/issues/{pr["number"]}/labels/{LABEL}', method='DELETE')
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    api(f'/repos/{repo}/issues/{pr["number"]}/comments', {'body': (
        f'Refresh bot (CI-004): {why} This pull request has left the merge queue: the `automerge` label and '
        'auto-merge are off, and the next data pull request goes ahead. Fix it, push, and add the label again after review.')})


def queue(repo):
    """CI-004: data pull requests labelled automerge go to main one at a time, oldest first. While one is fresh (being
    checked or merging), wait; otherwise bring the oldest stale one up to main. Labelled ones that went red leave the
    queue. Prints GITHUB_OUTPUT lines (number= empty: nothing to refresh)."""
    pick, busy = None, None
    for pr in sorted(paged(f'/repos/{repo}/pulls?state=open&base=main'), key=lambda p: p['number']):
        if (LABEL not in [l['name'] for l in pr['labels']] or pr['draft']
                or pr['head']['repo'] is None or pr['head']['repo']['full_name'] != repo):
            continue
        files = [f['filename'] for f in paged(f'/repos/{repo}/pulls/{pr["number"]}/files')]
        if not any(matches(CFG['fresh_paths'], f) for f in files):
            continue   # code and docs pull requests merge on their own
        state = pr_state(repo, pr)
        print(f'#{pr["number"]}: {state}', file=sys.stderr)
        if state == 'red':
            leave_queue(repo, pr, '`ci-gate` failed on this branch.')
        elif state == 'in flight' and busy is None:
            busy = pr['number']
        elif state == 'stale' and pick is None:
            pick = pr
    if busy is not None or pick is None:
        print(f'Nothing to refresh ({"#%d is on its way in" % busy if busy else "no stale labelled data pull request"}).',
              file=sys.stderr)
        print('number=')
        return
    print(f'Refreshing #{pick["number"]}.', file=sys.stderr)
    print(f'number={pick["number"]}\nhead_sha={pick["head"]["sha"]}\nhead_ref={pick["head"]["ref"]}\nnode_id={pick["node_id"]}')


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
    if argv[:1] == ['outside-generated']:
        bad = [f for f in sys.stdin.read().splitlines() if f and not matches(CFG['generated'], f)]
        print('\n'.join(bad))
        return 1 if bad else 0
    if argv[:1] == ['queue']:
        queue(os.environ['REPO']); return 0
    print(__doc__); return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
