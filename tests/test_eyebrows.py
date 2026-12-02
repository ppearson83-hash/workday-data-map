"""AI-038: every module page names its section in the eyebrow above its title (docs/BRAND.md section 3).

A module page is any page with a hero (`ds-hero`) or a page listed below. Its first eyebrow must start with the
label of the section its module sits in (architecture/modules.json), e.g. "Check · Module usage". A new page
with a hero fails here until it is added to PAGES with its module.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Page source -> the module it belongs to in architecture/modules.json.
PAGES = {
    'activity/page.py': 'activity',
    'usage/page.py': 'usage',
    'timeline/render.mjs': 'capture',
    'health/page.mjs': 'health',
    'connections/page.mjs': 'connections',
    'backlog/tools/decision_pack.py': 'backlog',
    'explorer/view-opmodel.js': 'opmodel',
    'explorer/view-industry.js': 'industry',
    'explorer/view-integrations.js': 'datamap',
}
# Hero pages that are not one module's page: the section hubs name their own section from SECTIONS,
# and All pages spans every section.
NOT_MODULE_PAGES = {'explorer/view-hubs.js', 'explorer/nav.js'}
SEARCH = ['activity', 'usage', 'timeline', 'health', 'connections', 'backlog/tools', 'explorer', 'assessment',
          'integrations', 'local', 'apps', 'mcp', 'opmodel', 'industry', 'architecture']
EYEBROW = re.compile(r'class="ds-eyebrow">([^<$]+)')
HERO_EYEBROW = re.compile(r'class="ds-hero[^"]*"[^>]*>\s*<(?:span|p) class="ds-eyebrow">([^<$]+)')


def sections():
    mods = json.loads((ROOT / 'architecture/modules.json').read_text())
    mods = mods['modules'] if isinstance(mods, dict) else mods
    return {m['id']: m.get('section') for m in mods}


LABELS = {'map': 'Map', 'check': 'Check', 'build': 'Build', 'move': 'Move', 'platform': 'Platform'}


class TestEyebrows(unittest.TestCase):
    def test_every_hero_page_is_listed(self):
        found = set()
        for d in SEARCH:
            for p in (ROOT / d).rglob('*'):
                if p.suffix in ('.py', '.mjs', '.js') and 'sample' not in p.parts and 'tests' not in p.parts:
                    if 'class="ds-hero' in p.read_text(errors='ignore'):
                        found.add(str(p.relative_to(ROOT)))
        missing = found - set(PAGES) - NOT_MODULE_PAGES
        self.assertFalse(missing, f'pages with a hero but no entry in PAGES (add them with their module): {sorted(missing)}')

    def test_eyebrow_names_section(self):
        sec = sections()
        for page, mod in PAGES.items():
            with self.subTest(page=page):
                self.assertIn(mod, sec, f'{mod} is not a module in architecture/modules.json')
                label = LABELS[sec[mod]]
                src = (ROOT / page).read_text()
                brows = HERO_EYEBROW.findall(src) or EYEBROW.findall(src)[:1]
                self.assertTrue(brows, f'{page} has no eyebrow')
                for b in brows:
                    self.assertTrue(b == label or b.startswith(label + ' · '),
                                    f'{page}: eyebrow "{b}" should start with "{label} · "')

    def test_check_fails_without_section(self):
        src = '<section class="ds-hero"><p class="ds-eyebrow">Module usage</p><h1 class="ds-title">x</h1>'
        b = HERO_EYEBROW.findall(src)[0]
        self.assertFalse(b == 'Check' or b.startswith('Check · '))


if __name__ == '__main__':
    unittest.main()
