"""MAP-034: the engine and Tenant Build check requests against our own field lists, including the public load
and export operations in api_fields/fields_public.parquet. Here because the engine needs lxml (engine CI)."""
import os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


def test_engine_and_tenant_build_validate_against_the_lists():
    sys.path.insert(0, os.path.join(ROOT, 'engine'))
    from ie import fieldcheck
    import json
    for op in json.load(open(os.path.join(ROOT, 'tenantbuild', 'schemas.json')))['operations']:
        assert fieldcheck.fields(op), op
    assert fieldcheck.fields('Absence_Management.Put_Carryover_Override')
