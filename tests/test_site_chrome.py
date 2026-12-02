"""AI-036: pages rendered in Python carry the shared site header and footer from the design system.

design/build.mjs renders siteHeader and siteFooter (design/src/charts.mjs) into design/dist/chrome.json, and
design/chrome.py hands them to Python pages. No Python page copies the header or footer markup itself.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from design.chrome import site_footer, site_header  # noqa: E402

PAGES = ['usage/page.py', 'activity/page.py', 'assessment/report_html.py']


def test_each_report_uses_the_shared_header_and_footer():
    for p in PAGES:
        src = (ROOT / p).read_text()
        assert 'from design.chrome import site_footer, site_header' in src, p
        assert 'site_header("check"' in src and 'site_footer()' in src, p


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
    assert 'not affiliated with or endorsed by Workday' in site_footer()
    try:
        site_header('nowhere')
    except ValueError:
        pass
    else:
        raise AssertionError('an unknown section is refused')


def test_the_people_assessment_sample_carries_them():
    page = (ROOT / 'assessment/sample/report.html').read_text()
    assert page.count('class="ds-topbar"') == 1 and page.count('class="ds-site-footer"') == 1
    assert '/#check' in page


def test_chrome_json_is_current():
    r = subprocess.run(['node', 'design/build.mjs', '--check'], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
