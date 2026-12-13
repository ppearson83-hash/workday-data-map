"""MAP-027: the Project status page inlines the shared design system, so it must match design/dist."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "backlog" / "status" / "index.html"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_inlined_design_matches_dist():
    r = subprocess.run(["node", "backlog/status/sync_design.mjs", "--check"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_page_uses_tokens_and_charset():
    html = PAGE.read_text(encoding="utf-8")
    assert '<meta charset="utf-8">' in html
    page_css = html.split("/* ds:end design.css */", 1)[1].split("</style>", 1)[0]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", page_css), "use design tokens, not hex colours"
    # every headline tile carries a one-sentence meaning
    code = html.split("/* ds:end charts.mjs */", 1)[1]
    tiles = [t.split("})", 1)[0] for t in code.split("statTile({")[1:]]
    assert len(tiles) >= 5 and all("note:" in t for t in tiles)


def test_status_page_uses_shared_header():
    """AI-037: the shared site header and Tenant Atlas mark, one theme toggle (the header's)."""
    html = PAGE.read_text(encoding="utf-8")
    code = html.split("/* ds:end charts.mjs */", 1)[1]
    assert "siteHeader({" in code and 'id="siteHeader"' in html
    start = html.index('<div id="siteHeader">')
    page = html[start:html.index("<script>", start)]
    assert "data-theme-toggle" not in page, "the header brings the theme toggle"
