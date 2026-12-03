"""AI-036: pages rendered in Python carry the shared site header and footer from the design system.

design/build.mjs renders siteHeader and siteFooter (design/src/charts.mjs) into design/dist/chrome.json, and
design/chrome.py hands them to Python pages. No Python page copies the header or footer markup itself.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from design.chrome import chrome_css, site_footer, site_header  # noqa: E402

PAGES = ['usage/page.py', 'activity/page.py', 'assessment/report_html.py', 'assessment/scenarios/page.py',
         'health/dataconfig/pack_page.py', 'health/staffside/staff_page.py', 'tenantbuild/tb/beforeafter.py']


def test_each_report_uses_the_shared_header_and_footer():
    for p in PAGES:
        src = (ROOT / p).read_text()
        assert 'from design.chrome import SITE, ' in src and 'site_footer, site_header' in src, p
        # opened from a file or a private route: absolute links, and no promise that the page holds no tenant data
        assert re.search(r'site_header\("(map|check|build|move|platform)"', src) and 'base=SITE' in src and 'site_footer(base=SITE, local=True)' in src, p


def test_no_python_page_hand_copies_the_chrome():
    files = subprocess.run(['git', 'ls-files', '*.py'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    for f in files:
        if f == 'design/chrome.py' or f.startswith('tests/'):
            continue
        src = (ROOT / f).read_text(errors='ignore')
        assert 'ds-topbar' not in src and 'ds-site-footer' not in src, f'{f} copies the site header or footer markup'


def test_header_marks_the_section_and_escapes_the_page():
    h = site_header('check', 'Pay <equity> & more')
    assert 'class="ds-topbar"' in h and 'aria-current="true"' in h and 'ds-sec--check' in h
    assert 'Pay &lt;equity&gt; &amp; more' in h and '<equity>' not in h
    assert 'data-theme-toggle' in h and 'data-theme-toggle' not in site_header('check', 'x', toggle=False)
    assert 'aria-current' not in site_header()
    assert 'href="/#check"' in h and 'href="https://x.test/#check"' in site_header('check', 'x', base='https://x.test/')
    try:
        site_header('', 'Orphan page')
    except ValueError:
        pass
    else:
        raise AssertionError('a page name without a section is refused')
    assert 'not affiliated with or endorsed by Workday' in site_footer()
    assert "never a customer&#39;s tenant data" in site_footer() or "never a customer's tenant data" in site_footer()
    local = site_footer(local=True)
    assert 'tenant data' in local and 'never a customer' not in local and 'not part of the public site' in local
    try:
        site_header('nowhere')
    except ValueError:
        pass
    else:
        raise AssertionError('an unknown section is refused')


def test_the_people_assessment_sample_carries_them():
    page = (ROOT / 'assessment/sample/report.html').read_text()
    assert page.count('class="ds-topbar"') == 1 and page.count('class="ds-site-footer"') == 1
    assert 'href="https://workday-data-map.wdmap.workers.dev/#check"' in page
    # only the header and footer styles are inlined, not all of design.css, and they sit in a .ds wrapper
    assert '.ds-topbar' in page and '.ds-table' not in page and page.count('<div class="ds" style="display:contents">') == 2


def test_chrome_css_keeps_only_header_and_footer_rules():
    css = chrome_css()
    assert '.ds-topbar' in css and '.ds-site-footer' in css and '.ds-menu' in css
    assert '.ds-table' not in css and '.ds-card' not in css and ':root {' not in css


def test_chrome_json_is_current():
    r = subprocess.run(['node', 'design/build.mjs', '--check'], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
