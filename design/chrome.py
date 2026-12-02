"""AI-036: the shared site header and footer for pages rendered in Python.

The JS pages call siteHeader and siteFooter from design/src/charts.mjs. Python pages cannot import that module, so
design/build.mjs renders both into design/dist/chrome.json, and this module hands them out. A page never copies the
header markup itself: tests/test_site_chrome.py fails when one does.

    from design.chrome import SITE, site_header, site_footer
    html = f'<body class="ds">{site_header("check", "Module usage", base=SITE)}<main class="ds-page">...</main>{site_footer(base=SITE, local=True)}'

A report opened from a file or a private route passes base=SITE, so its links go to the public site instead of
file:///, and local=True, so the footer does not promise that the page holds no tenant data. A page that inlines
only the header and footer styles, not all of design.css, uses chrome_css().
"""
import html
import json
import re
from pathlib import Path

DIST = Path(__file__).resolve().parent / "dist"
CHROME = DIST / "chrome.json"
SITE = "https://workday-data-map.wdmap.workers.dev"
LOCAL_NOTE = ("This report was generated locally from the data it was given, which may be a customer's tenant data. "
              "It is not part of the public site.")
# Rules chrome_css() keeps from design.css: the header, its menus, the crumb and the footer.
_CHROME_RULE = re.compile(r"\.ds-(?:topbar|brand|mark|sec|nav|secwrap|menu|crumb|site-footer|theme-toggle)(?![a-z])")
_chrome = None


def _load():
    global _chrome
    if _chrome is None:
        _chrome = json.loads(CHROME.read_text())
    return _chrome


def site_header(section: str = "", page: str = "", toggle: bool = True, base: str = "") -> str:
    """The top bar: brand, the five sections with their menus, the current section marked and the page in a crumb.

    toggle=False leaves out the theme button, for a page that does not include design/dist/ui.js.
    base prefixes every link (SITE for a page opened from a file); empty keeps them root-relative."""
    c = _load()
    key = section or "none"
    if key not in c["header"]:
        raise ValueError(f"design.chrome: unknown section {section!r}; one of {', '.join(k for k in c['header'] if k != 'none')}")
    if page and not section:
        raise ValueError("design.chrome: a page name shows in the crumb under its section, so it needs a section")
    out = c["header"][key].replace(c["page_placeholder"], html.escape(page)).replace(c["base_placeholder"], html.escape(base.rstrip("/")))
    return out if toggle else out.replace(c["toggle_button"], "")


def site_footer(base: str = "", local: bool = False) -> str:
    """The footer every page ends with: what this is, and that it is independent of Workday.

    local=True is for a report generated from data it was given: it drops the site's promise that a page shows
    only catalogue metadata or sample data, which such a report cannot make."""
    c = _load()
    out = c["footer"].replace(c["base_placeholder"], html.escape(base.rstrip("/")))
    return out.replace(c["public_note"], html.escape(LOCAL_NOTE)) if local else out


def _rules(css: str):
    """Top-level blocks of a stylesheet as (prelude, body) pairs; comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i, depth, start, out = 0, 0, 0, []
    for i, ch in enumerate(css):
        if ch == "{":
            if depth == 0:
                brace = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                out.append((css[start:brace].strip(), css[brace + 1:i]))
                start = i + 1
    return out


def chrome_css() -> str:
    """The design tokens plus only the design.css rules the header and footer need, wrapped in .ds by the caller.

    For a self-contained report that keeps its own styles: about a fifth of design.css, so the page does not carry
    the whole design system for one header."""
    keep = []
    for pre, body in _rules((DIST / "design.css").read_text()):
        if pre.startswith("@media"):
            inner = [f"{p}{{{b}}}" for p, b in _rules(body) if _CHROME_RULE.search(p)]
            if inner:
                keep.append(f"{pre}{{{''.join(inner)}}}")
        elif _CHROME_RULE.search(pre) or pre in (".ds, .ds *, .ds *::before, .ds *::after", ".ds a", ".ds a:hover"):
            keep.append(f"{pre}{{{body.strip()}}}")
    # Tokens scoped to .ds rather than :root, so a report's own :root colours (the assessment has --ink, --accent)
    # neither override the header's nor get overridden by them.
    tokens = (DIST / "tokens.css").read_text()
    for old, new in ((':root:not([data-theme="light"])', ':root:not([data-theme="light"]) .ds'),
                     (':root[data-theme="dark"]', ':root[data-theme="dark"] .ds'), (":root {", ".ds {")):
        tokens = tokens.replace(old, new)
    assert ":root {" not in tokens, "design.chrome: tokens.css changed shape; update chrome_css()"
    return tokens + "\n" + "\n".join(keep) + "\n"
