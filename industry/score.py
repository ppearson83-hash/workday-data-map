"""IND-002: score a tenant Financial Data Model profile against every industry framework (industry/frameworks.json).

A profile is a small JSON summary of a tenant's FDM (shape: industry/sample_profile.json). Real tenant profiles and
their scores are tenant data: keep them in the private store, never in the repo or on the public site (SEC-003).

Run: python3 industry/score.py <profile.json> --out <private dir>
     writes <dir>/industry_scores.json and <dir>/industry_scores.md

Score per industry (and per sub-sector, which adds its own items to the industry's):
  fit = 40% signature accounts + 30% signature worktags + 20% books and ledgers + 10% other signals
The verdict names the best industry only when its fit is at least VERDICT_MIN; otherwise it is 'generic'.
Each item names a decision (D1..D8), so every framework also gets a coverage figure per decision.
A worktag counts only when the tenant has values for its type, or an active custom worktag or custom organization
whose name matches. A journal source signal counts only for sources the customer created.
"""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
WEIGHTS = {'accounts': 0.4, 'worktags': 0.3, 'books': 0.2, 'signals': 0.1}
VERDICT_MIN = 50


def load_frameworks(path=None):
    return json.load(open(path or os.path.join(HERE, 'frameworks.json'), encoding='utf-8'))


def _any(patterns, values):
    """First value (original case) matching any pattern, or None."""
    for v in values:
        lv = v.lower()
        for p in patterns:
            if re.search(p, lv):
                return v
    return None


class Profile:
    def __init__(self, p):
        self.p = p
        self.accounts = [f"{a.get('code', '')} {a['name']}".strip() for a in (p.get('accounts') or [])]
        self.account_names = [a['name'] for a in (p.get('accounts') or [])]
        self.wt_values = {k: v for k, v in (p.get('worktag_values') or {}).items() if v}
        g = lambda k: list(p.get(k) or [])
        self.custom = [c['name'] for c in g('custom_worktags') + g('custom_organizations') if c.get('active', True)]
        self.books = g('books') + g('book_codes')
        self.ledgers = g('ledger_types')
        self.lists = {
            'journal_source': [j['name'] for j in g('journal_sources') if not j.get('workday_source', True)],
            'spend_category': g('spend_categories'),
            'revenue_category': g('revenue_categories'),
            'posting_rule': g('posting_rules'),
            'sales_item': g('sales_items'),
            'book_code': g('book_codes'),
        }

    def account(self, it):
        for p in it['match']:
            for i, n in enumerate(self.account_names):
                if re.search(p, n.lower()):
                    return self.accounts[i]
        return None

    def worktag(self, it):
        for t in it.get('types', []):
            if t in self.wt_values:
                return f'{t} ({self.wt_values[t]} values)'
        hit = _any(it.get('match', []), self.custom)
        return f'custom: {hit}' if hit else None

    def book(self, it):
        return _any(it['match'], self.ledgers if it.get('ledger') else self.books)

    def signal(self, it):
        return _any(it['match'], self.lists.get(it['kind'], []))


def _grade(items, fn):
    out = []
    for it in items:
        ev = fn(it)
        out.append({'name': it['name'], 'd': it['d'], 'hit': ev is not None, 'evidence': ev})
    return out


def score_items(prof, items):
    res = {
        'accounts': _grade(items.get('accounts', []), prof.account),
        'worktags': _grade(items.get('worktags', []), prof.worktag),
        'books': _grade(items.get('books', []), prof.book),
        'signals': _grade(items.get('signals', []), prof.signal),
    }
    parts, wsum = {}, 0.0
    for k, w in WEIGHTS.items():
        n = len(res[k])
        if n:
            parts[k] = sum(x['hit'] for x in res[k]) / n
            wsum += w
    fit = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()) / wsum) if wsum else 0
    per_d = {}
    for k in res:
        for x in res[k]:
            d = per_d.setdefault(x['d'], [0, 0])
            d[0] += x['hit']; d[1] += 1
    return {'fit': fit, 'parts': {k: round(100 * v) for k, v in parts.items()},
            'decisions': {d: {'hit': h, 'of': n, 'pct': round(100 * h / n)} for d, (h, n) in sorted(per_d.items())},
            'items': res,
            'missing': [x['name'] for k in res for x in res[k] if not x['hit']]}


def score(profile, fw=None):
    fw = fw or load_frameworks()
    prof = Profile(profile)
    out = []
    for ind in fw['industries']:
        base = {k: ind.get(k, []) for k in ('accounts', 'worktags', 'books', 'signals')}
        r = score_items(prof, base)
        r.update({'id': ind['id'], 'name': ind['name'], 'group': ind['group'], 'sub_sectors': []})
        for sub in ind.get('sub_sectors', []):
            items = {k: base[k] + sub.get(k, []) for k in ('accounts', 'worktags')}
            items.update({'books': base['books'], 'signals': base['signals']})
            sr = score_items(prof, items)
            own = score_items(prof, {k: sub.get(k, []) for k in ('accounts', 'worktags')})
            r['sub_sectors'].append({'id': sub['id'], 'name': sub['name'], 'fit': sr['fit'], 'own_items_hit': sum(x['hit'] for k in own['items'] for x in own['items'][k]),
                                     'own_items': sum(len(own['items'][k]) for k in own['items']), 'missing': own['missing']})
            s = r['sub_sectors'][-1]; s['own_pct'] = round(100 * s['own_items_hit'] / s['own_items']) if s['own_items'] else 0
        out.append(r)
    ranked = sorted([r for r in out if r['id'] != 'generic'], key=lambda r: -r['fit'])
    generic = next(r for r in out if r['id'] == 'generic')
    best = ranked[0]
    lead = best['fit'] - ranked[1]['fit'] if len(ranked) > 1 else best['fit']
    # Generic is a floor most tenants cover in full, so an industry is named only when its own signature items
    # reach half the model; below that the tenant is generic, however the industries rank among themselves.
    verdict = ('generic' if best['fit'] < VERDICT_MIN
               else best['id'] if lead >= 10 else f"{best['id']} (close to {ranked[1]['id']})")
    return {'version': fw['version'], 'profile': profile.get('label', ''), 'verdict': verdict,
            'generic_fit': generic['fit'], 'ranking': [{'id': r['id'], 'name': r['name'], 'fit': r['fit']} for r in ranked],
            'industries': out}


def to_markdown(res, fw=None):
    fw = fw or load_frameworks()
    dn = {d['id']: d['name'] for d in fw['decisions']}
    L = [f"# Industry fit: {res['profile']}", '',
         f"Verdict: **{res['verdict']}**. Generic baseline coverage {res['generic_fit']}%.", '',
         '| Industry | Fit | Accounts | Worktags | Books | Signals |', '|---|---|---|---|---|---|']
    by = {r['id']: r for r in res['industries']}
    for r in [by['generic']] + [by[x['id']] for x in res['ranking']]:
        p = r['parts']
        L.append(f"| {r['name']} | {r['fit']} | {p.get('accounts', '-')} | {p.get('worktags', '-')} | {p.get('books', '-')} | {p.get('signals', '-')} |")
    for r in [by['generic']] + [by[x['id']] for x in res['ranking']]:
        L += ['', f"## {r['name']} ({r['fit']})", '',
              'Decisions: ' + ', '.join(f"{d} {dn[d]} {v['hit']}/{v['of']}" for d, v in r['decisions'].items()), '']
        hits = [f"{x['name']} ({x['evidence']})" for k in r['items'] for x in r['items'][k] if x['hit']]
        L.append('Found: ' + ('; '.join(hits) if hits else 'nothing'))
        L.append('')
        L.append('Missing: ' + ('; '.join(r['missing']) if r['missing'] else 'nothing'))
        for s in r['sub_sectors']:
            L.append(f"- {s['name']}: fit {s['fit']}, own items {s['own_items_hit']}/{s['own_items']} ({s['own_pct']}%). Missing: {'; '.join(s['missing']) or 'nothing'}")
    return '\n'.join(L) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('profile')
    ap.add_argument('--out', required=True, help='a folder in the private store; scores are tenant data and never go in the repo')
    a = ap.parse_args(argv)
    prof = json.load(open(a.profile, encoding='utf-8'))
    fw = load_frameworks()
    res = score(prof, fw)
    out = a.out
    os.makedirs(out, exist_ok=True)
    json.dump(res, open(os.path.join(out, 'industry_scores.json'), 'w'), indent=1)
    open(os.path.join(out, 'industry_scores.md'), 'w').write(to_markdown(res, fw))
    print(f"verdict {res['verdict']}; " + ', '.join(f"{r['id']} {r['fit']}" for r in res['ranking'][:5]))


if __name__ == '__main__':
    sys.exit(main())
