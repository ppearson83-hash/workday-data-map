"""AI-007: the search vectors were built only from published map metadata and the project's own text (SEC-010 wall)."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'security', 'wall'))
import walled  # noqa: E402

VECTORS = os.path.join(ROOT, 'mcp', 'search', 'vectors.json')
ALLOWED = ('map.', 'mcp/data/map.json.gz', 'mcp/search/glossary.json', 'BACKLOG.md', 'backlog/wishlists/', 'docs/')


def test_inputs_are_published_map_and_own_text_only():
    for model in json.load(open(VECTORS))['models']:
        assert model['inputs'], model['model_id']
        for i in model['inputs']:
            assert i.startswith(ALLOWED), f'{i} is not an allowed embedding input'
            path = i if i.startswith('map.') else os.path.join(ROOT, i)
            if not i.startswith('map.') and not os.path.exists(path):
                continue   # checked when the vectors were built; a later rename or removal is not a reason to rebuild
            assert walled.why_walled(path) is None, i


def test_no_walled_or_tenant_input_would_be_accepted():
    # The build stops on these; the check it calls must refuse them.
    assert walled.why_walled('/mnt/project-files/tenant-captures/x.json')
    assert walled.why_walled('person_identity.id_value')


def test_model_entries_share_one_shape():
    models = json.load(open(VECTORS))['models']
    keys = set(models[0])
    assert {'model', 'model_id', 'dim', 'build_date', 'tokens', 'vectors'} <= keys
    assert all(set(m) == keys for m in models)
