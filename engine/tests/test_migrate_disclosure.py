"""INT-025 with INT-014: the migration's disclosure pages (migrate/disclosure/, written by migrate/src/disclosure.js)
are exactly what the engine's own disclosure code renders from the same record, so the two never drift apart."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import disclosure

D = os.path.join(os.path.dirname(__file__), '..', '..', 'migrate', 'disclosure')


def test_migrate_disclosure_pages_match_the_engine():
    rec = json.load(open(os.path.join(D, 'disclosure.json')))
    assert open(os.path.join(D, 'DISCLOSURE.md')).read() == disclosure.disclosure_md(rec)
    assert open(os.path.join(D, 'STAFF_SHEET.md')).read() == disclosure.staff_md(rec)
    assert open(os.path.join(D, 'disclosure.json')).read() == json.dumps(rec, indent=2, ensure_ascii=False) + '\n'
