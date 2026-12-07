"""AI-038: every module page names its section in the eyebrow above its title (docs/BRAND.md section 3).

A module page is any page with a hero (`ds-hero`) or a page listed below. Its first eyebrow must start with the
label of the section its module sits in (architecture/modules.json; for explorer views, design/src/charts.mjs), e.g. "Check · Module usage". A new page
with a hero fails here until it is added to PAGES with its module.
"""
import json
import re
import subprocess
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
    # Explorer views take the section that design/src/charts.mjs SECTIONS puts them in, which is where the
    # site menus show them (Integration types sits under Map although the integration engine is a Build module).
    'explorer/view-opmodel.js': 'view:opmodel',
    'explorer/view-industry.js': 'view:industry',
    'explorer/view-integrations.js': 'view:integrations',
    'explorer/view-mydata.js': 'view:mydata',
    'explorer/view-lineage.js': 'view:lineage',
    'explorer/view-health.js': 'view:health',
    'explorer/view-procscore.js': 'view:procscore',
    'explorer/view-whatif.js': 'view:whatif',
    'explorer/view-connectors.js': 'view:connectors',
}
# Hero pages that are not one module's page: the section hubs name their own section from SECTIONS,
# and All pages spans every section.
NOT_MODULE_PAGES = {'explorer/view-hubs.js', 'explorer/nav.js'}
SKIP_DIRS = ('public/', 'vendor/', 'design/dist/', 'node_modules/')
HERO = re.compile(r'''class=["'][^"']*\bds-hero\b''')
EYEBROW = re.compile(r'''class=["'][^"']*\bds-eyebrow\b[^"']*["'][^>]*>([^<]*)''')


def page_sources():
    out = subprocess.run(['git', 'ls-files', '*.py', '*.mjs', '*.js'], cwd=ROOT, capture_output=True, text=True, check=True)
    return [f for f in out.stdout.split() if not f.startswith(SKIP_DIRS) and '/sample/' not in f
            and '/test' not in f and not f.startswith('e2e/')]


def hero_eyebrows(src):
    """The first eyebrow after each hero, or None when a hero has no eyebrow before its title."""
    out = []
    for m in HERO.finditer(src):
        rest = src[m.end():]
        end = re.search(r'<h1|</section>|</header>', rest)
        e = EYEBROW.search(rest[:end.start() if end else 800])
        out.append(e.group(1).strip() if e else None)
    return out


def view_sections():
    src = (ROOT / 'design/src/charts.mjs').read_text()
    out = {}
    for sid, views in re.findall(r"\{ id: '(\w+)',[^}]*?views: \[([^\]]*)\]", src):
        for v in re.findall(r"'([\w-]+)'", views):
            out[v] = sid
    return out


def sections():
    mods = json.loads((ROOT / 'architecture/modules.json').read_text())
    mods = mods['modules'] if isinstance(mods, dict) else mods
    return {m['id']: m.get('section') for m in mods}


LABELS = {'map': 'Map', 'check': 'Check', 'build': 'Build', 'move': 'Move', 'platform': 'Platform'}


class TestEyebrows(unittest.TestCase):
    def test_every_hero_page_is_listed(self):
        found = {f for f in page_sources() if HERO.search((ROOT / f).read_text(errors='ignore'))}
        self.assertIn('usage/page.py', found)
        missing = found - set(PAGES) - NOT_MODULE_PAGES
        self.assertFalse(missing, f'pages with a hero but no entry in PAGES (add them with their module): {sorted(missing)}')

    def test_eyebrow_names_section(self):
        sec, views = sections(), view_sections()
        for page, mod in PAGES.items():
            with self.subTest(page=page):
                if mod.startswith('view:'):
                    section = views.get(mod[5:])
                    self.assertTrue(section, f'{mod[5:]} is not in any section in design/src/charts.mjs')
                else:
                    self.assertIn(mod, sec, f'{mod} is not a module in architecture/modules.json')
                    section = sec[mod]
                    self.assertIn(section, LABELS, f'module {mod} has no section in architecture/modules.json')
                label = LABELS[section]
                src = (ROOT / page).read_text()
                brows = hero_eyebrows(src) or [m.strip() for m in EYEBROW.findall(src)[:1]]
                self.assertTrue(brows, f'{page} has no eyebrow')
                for b in brows:
                    self.assertTrue(b and (b == label or b.startswith(label + ' · ')),
                                    f'{page}: eyebrow "{b}" should start with "{label} · "')

    def test_check_fails_without_section(self):
        src = '<section class="ds-hero"><p class="ds-eyebrow">Module usage</p><h1 class="ds-title">x</h1>'
        b = hero_eyebrows(src)[0]
        self.assertFalse(b == 'Check' or b.startswith('Check · '))
        self.assertEqual(hero_eyebrows("<header class='x ds-hero'><h1>No eyebrow</h1>"), [None])


if __name__ == '__main__':
    unittest.main()
