"""MAP-036 / docs/BRAND.md rule 6: no section drop-down lists more pages than the brand allows (nine for Map, six for the
others), and every folded page keeps its section, its PAGES line and a link from its parent view."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = """
const m = await import(process.argv[1]);
const out = {};
for (const s of m.SECTIONS) out[s.id] = { menu: m.menuViews(s.id), views: s.views,
  dropdown: (m.sectionMenu(s.id).match(/<li>/g) || []).length };
console.log(JSON.stringify({ sections: out, folded: m.FOLDED, max: m.MENU_MAX, pages: Object.keys(m.PAGES),
  index: m.siteIndex().filter(p => p.parent).map(p => [p.view, p.parent]) }));
"""


def load():
    src = (ROOT / 'design/dist/charts.mjs').as_uri()
    r = subprocess.run(['node', '--input-type=module', '-e', JS, src], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


M = load()


def test_no_section_menu_exceeds_the_brand_limit():
    for sid, s in M['sections'].items():
        limit = M['max'].get(sid, M['max']['default'])
        assert s['dropdown'] <= limit, f'{sid} drop-down has {s["dropdown"]} entries, rule 6 allows {limit}: fold a page (FOLDED)'
        # The drop-down itself never lists a folded page (EXTRAS such as private pages may add rows of their own).
        assert not [v for v in M['folded'] if v in s['menu']]


def test_folded_pages_keep_section_page_line_and_parent_link():
    index = {v: p for v, p in M['index']}
    for child, parent in M['folded'].items():
        sec = [sid for sid, s in M['sections'].items() if child in s['views']]
        assert sec and parent in M['sections'][sec[0]]['menu'], (child, parent)
        assert child in M['pages'] and index.get(child) == parent
    # The parent view links to each folded page (explorer views or the static index.html section)
    html = (ROOT / 'index.html').read_text() + (ROOT / 'explorer/view-tables.js').read_text()
    for child in M['folded']:
        assert f'href="#{child}"' in html, child


def test_brand_doc_records_the_folds():
    brand = (ROOT / 'docs/BRAND.md').read_text()
    for child, parent in M['folded'].items():
        assert f'`#{child}`' in brand and f'`#{parent}`' in brand, child
