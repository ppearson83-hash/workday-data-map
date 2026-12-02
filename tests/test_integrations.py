"""INT-036: integration types catalogue and the private inventory's classification and mapping (synthetic rows)."""
import importlib.util, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location('int_build', os.path.join(ROOT, 'integrations', 'build.py'))
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
FAMS = b.families()


def sysrow(template, category=None, inbound=False, outbound=False, ops=(), transformation=None):
    r = {'systemName': 'Synthetic integration', 'integrationTemplate': {'descriptor': template} if template else None,
         'integrationTemplateCategory': [{'descriptor': category}] if category else [], 'inbound': inbound, 'outbound': outbound,
         'webServiceOperations': [{'descriptor': f'{o} (Web Service)'} for o in ops]}
    if transformation:
        r['transformationType'] = transformation
    return r


def test_catalogue_is_complete_and_has_no_tenant_detail():
    ids = [f['id'] for f in FAMS]
    assert len(ids) == len(set(ids)) and ids[-1] == 'other_delivered'
    for f in FAMS:
        assert f['name'] and f['group'] and f['maps_to'] and f['source_kind'] and f['runs_as'] and f['recognise'], f['id']
    text = json.dumps(FAMS)
    assert 'isu-' not in text and 'INT ' not in text       # no tenant integration or account names


def test_classification():
    c = lambda *a, **k: b.classify(sysrow(*a, **k), FAMS)
    assert c('Enterprise Interface Builder', 'Integration', inbound=True, ops=['Put_Location']) == ('eib_inbound', 'inbound')
    assert c('Enterprise Interface Builder', 'Integration', outbound=True) == ('eib_outbound', 'outbound')
    assert c('Enterprise Interface Builder', 'Integration', outbound=True, ops=['Get_Workers'])[0] == 'eib_web_service'
    assert c('WPN - ISO 20022 V3 (Enhanced Performance)', 'Cloud Connect for Financials')[0] == 'banking'
    assert c('HMRC Real Time Information', 'Cloud Connect for Payroll')[0] == 'statutory'
    assert c('DSN Polling (Machine to Machine)', 'Cloud Connect for Payroll')[0] == 'cloud_connect_payroll'
    assert c('Core Connector: Worker', 'Integration')[0] == 'core_connector'
    assert c('Cloud Integration Template', 'Integration')[0] == 'studio'
    assert c('Something new', None)[0] == 'other_delivered'
    assert c('Enterprise Interface Builder', 'Integration')[0] == 'eib_other'          # direction not recorded
    one = sysrow('Generic 834 Connector'); one['integrationTemplateCategory'] = {'descriptor': 'Cloud Connect for Benefits'}
    assert b.classify(one, FAMS)[0] == 'cloud_connect_benefits'                       # a single reference, not a list
    dt = sysrow('Document Transformation', 'Integration'); dt['transformationType'] = {'descriptor': 'XSLT'}
    b.classify(dt, FAMS)                                                               # a reference object does not crash


def test_operations_reach_the_data_map():
    tables, services, bps, via = b.map_index()
    assert 'payment_event' in tables['Get_Payments'] | tables['get_payments']
    assert any(s.endswith('.Change_Benefits') for s in services['change_benefits'])
    assert bps['import_accounting_journal']
    assert b.op_name('Get Payments (Web Service)') == 'Get_Payments'


def test_versions_are_read_and_old_ones_flagged():
    api, rel = b.versions({'currentOMSVersion': {'descriptor': '2026.48'}}, [{'webServiceVersion': 'v44.0'}, {'version': 'v38.2'}])
    assert api == ['v44.0', 'v38.2'] and rel == ['2026.48']
    api, rel = b.versions({'currentOMSVersion': {'descriptor': '2026.48'}}, [{'isLatestVersion': True, 'currencyConversionVersion': 'x'}])
    assert api == [] and rel == ['2026.48']                                             # only version fields, only release-shaped values   # the OMS version is the tenant release, not an API version


def test_field_counts_read_the_public_field_list_first(tmp_path):
    out = b.field_counts({'Get_Payments': {'Cash_Management'}, 'Not_An_Operation': {'Nowhere'}}, str(tmp_path), str(tmp_path / 'f.csv'))
    assert out['get_payments']['source'] == 'data/api_fields.parquet' and out['get_payments']['response'] > 0
    assert out['not_an_operation']['source'] is None     # no schema folder entry: reported, not guessed
    assert b.op_name('Put W-2/W-2C Printing Election (Web Service)') == 'Put_W-2_W-2C_Printing_Election'


def test_every_family_pattern_exists_in_the_engine_patterns():
    import re
    ids = set(re.findall(r'^  - id: (\w+)$', open(os.path.join(ROOT, 'engine', 'knowledge', 'patterns.yaml')).read(), re.M))   # no yaml at the root
    assert all(f['pattern'] in ids for f in FAMS if f.get('pattern')), [f['pattern'] for f in FAMS if f.get('pattern') not in ids]
