"""python3 -m pytest engine/tests  (or python3 engine/tests/test_examples.py)
Rebuilds every example and checks the two build targets agree and the output meets the supplier spec."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import build

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
# Known, documented spec violations per example: the synthetic 'Not Known Value' row is the agreed Gender exception
EXPECTED = {'papdis': {('Gender', 'mandatory field is blank')}}


def check(name):
    r = build.run(os.path.join(EX, name))
    t = json.load(open(os.path.join(r['out'], 'test', 'test_report.json')))
    assert t['runtime_vs_xslt'] in ('identical', 'n/a (no XSLT for this format)'), t
    got = {(i['field'], i['error']) for i in t['validation']['issues']}
    assert got <= EXPECTED.get(name, set()), got - EXPECTED.get(name, set())
    return r


def test_papdis():
    r = check('papdis')
    assert r['pattern'] == 'eib_outbound' and r['add_ons'] == ['document_transformation']


def test_scim():
    r = check('scim')
    assert r['pattern'] == 'raas_external_pull' and r['summary']['by_kind'] == {'workday': 12}


if __name__ == '__main__':
    test_papdis(); test_scim(); print('ok')
