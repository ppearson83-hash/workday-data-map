"""AI-036: the shared site header and footer for pages rendered in Python.

The JS pages call siteHeader and siteFooter from design/src/charts.mjs. Python pages cannot import that module, so
design/build.mjs renders both into design/dist/chrome.json, and this module hands them out. A page never copies the
header markup itself: tests/test_site_chrome.py fails when one does.

    from design.chrome import site_header, site_footer
    html = f'<body class="ds">{site_header("check", "Module usage")}<main class="ds-page">...</main>{site_footer()}'
"""
import html
import json
from pathlib import Path

CHROME = Path(__file__).resolve().parent / "dist" / "chrome.json"
_chrome = None


def _load():
    global _chrome
    if _chrome is None:
        _chrome = json.loads(CHROME.read_text())
    return _chrome


def site_header(section: str = "", page: str = "", toggle: bool = True) -> str:
    """The top bar: brand, the five sections with their menus, the current section marked and the page in a crumb.

    toggle=False leaves out the theme button, for a page that does not include design/dist/ui.js."""
    c = _load()
    key = section or "none"
    if key not in c["header"]:
        raise ValueError(f"design.chrome: unknown section {section!r}; one of {', '.join(k for k in c['header'] if k != 'none')}")
    out = c["header"][key].replace(c["page_placeholder"], html.escape(page))
    return out if toggle else out.replace(c["toggle_button"], "")


def site_footer() -> str:
    """The footer every page ends with: what this is, and that it is independent of Workday."""
    return _load()["footer"]
