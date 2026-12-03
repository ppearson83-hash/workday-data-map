"""MAP-021: the 'Data about you' pages (data/worker_topics.json, explorer/view-mydata.js)."""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
BOOK = json.load(open(os.path.join(DATA, 'worker_topics.json')))
TOPICS = json.load(open(os.path.join(ROOT, 'pipeline', 'worker_topics.json')))['topics']
VIEW = open(os.path.join(ROOT, 'explorer', 'view-mydata.js')).read()
WANT = {'pay', 'bank', 'absence', 'address', 'national_id', 'performance', 'time', 'emergency'}


def test_one_page_per_topic_in_the_topic_file():
    assert [t['id'] for t in BOOK['topics']] == [t['id'] for t in TOPICS]
    assert {t['id'] for t in TOPICS} == WANT


def test_generated_not_hand_written_and_byte_identical(tmp_path):
    for f in os.listdir(DATA):
        if f.endswith('.parquet'):
            os.symlink(os.path.join(DATA, f), tmp_path / f)
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'pipeline', 'worker_topics.py'), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / 'worker_topics.json').read_bytes() == open(os.path.join(DATA, 'worker_topics.json'), 'rb').read(), \
        'data/worker_topics.json is stale: run pipeline/run.sh'


def test_tables_and_groups_with_sources():
    for t in BOOK['topics']:
        assert t['kept_in'] and t['locks'], t['id']
        for g in t['groups']:
            assert g['via'] and g['inferred'] and "not read from your company's setup" in g['says'], g
        for lock in t['locks']:
            assert lock['source'] == 'catalog' and 'not read from' in lock['says']
            # A group named on a lock is one the page lists, and the other way round.
            for name in lock['groups']:
                assert name in {g['group'] for g in t['groups']}, (t['id'], name)


def test_no_tenant_value_is_published():
    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k == 'source':
                    assert x in ('catalog', 'workday_docs', 'inferred', 'course manual'), x
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(BOOK)


def test_sent_to_suppliers_says_none_published_and_names_nobody():
    for t in BOOK['topics']:
        assert t['sent_out'] == {'published': False, 'text': t['sent_out']['text']}
        assert t['sent_out']['text'].startswith('No integrations published yet')


def test_plain_words_every_term_is_explained():
    # The fixed text (generator sentences and the view's own words) never uses a term the page does not explain.
    fixed = ' '.join(t['insight'][k] for t in BOOK['topics'] for k in ('found', 'why', 'todo')) + BOOK['basis']
    fixed += ' '.join(t['question'] + t['what'] for t in TOPICS)
    for term in ('business object', 'RLS', 'row-level'):
        assert term.lower() not in fixed.lower(), term
    glossary = re.search(r'const GLOSSARY = `(.*?)`;', VIEW, re.S).group(1)
    for term in ('Security domain', 'Security group', 'Record'):
        assert f'<dt>{term}</dt>' in glossary, term
    assert 'business objects' in glossary  # the Workday term appears only inside its explanation
    # Both the index and every topic page render the glossary.
    assert VIEW.count('${GLOSSARY}') == 2


SPEC = json.load(open(os.path.join(ROOT, 'pipeline', 'worker_topics.json')))


def test_every_topic_says_who_should_see_and_change_it():
    # Even where no delivered group is documented (bank, performance), the page answers the question.
    for t in BOOK['topics']:
        assert t['should']['view'], t['id']
        assert 'You, on your own record' in t['should']['view'] + t['should']['view_some'], t['id']
        # The topic answer is never more permissive than a lock's own rule.
        for lock in t['locks']:
            if lock['should']:
                assert set(t['should']['view']) <= set(lock['should']['view']), (t['id'], lock['domain'])
                assert set(t['should']['change']) <= set(lock['should']['change']), (t['id'], lock['domain'])
        for lock in t['locks']:
            if lock['should']:
                assert lock['should']['source'] in ('workday_docs', 'inferred', 'catalog', 'course manual')
                assert "not read from your company's setup" in lock['should']['says']


def test_excluded_domains_are_not_locks():
    for t, spec in zip(BOOK['topics'], SPEC['topics']):
        rx = re.compile('|'.join(x for x in (SPEC['exclude_all'], spec.get('exclude')) if x))
        assert not [l['domain'] for l in t['locks'] if rx.search(l['domain'])], t['id']
        assert all(rx.search(d) for d in t['left_out'])


def test_covers_handles_sub_and_parent_domains():
    import importlib.util
    spec = importlib.util.spec_from_file_location('worker_topics_mod', os.path.join(ROOT, 'pipeline', 'worker_topics.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # importing only defines functions; main() runs under __main__
    covers = mod.covers
    assert covers('Process: Requisition', 'Process: Requisition - View')
    assert not covers('Process: Requisition', 'Process: Requisitions')
    parents = SPEC['domain_parents']
    assert covers('Person Data: Home Contact Information', 'Person Data: Home Address', parents)
    assert not covers('Person Data: Home Contact Information', 'Person Data: Home Address')


def test_example_groups_are_not_shown():
    for t in BOOK['topics']:
        for g in t['groups']:
            assert 'example' not in (g['group'] + g['type']).lower(), g


def test_known_other_peoples_locks_are_left_out():
    # Fixed list, independent of the topic file's patterns: these guard other people or other data.
    left = {t['id']: set(t['left_out']) for t in BOOK['topics']}
    locks = {t['id']: {l['domain'] for l in t['locks']} for t in BOOK['topics']}
    for tid, dom in [('national_id', 'Process: Payroll Settlement'), ('bank', 'Manage: Student Payment Elections'),
                     ('address', 'Person Data: Work Address'), ('pay', 'Set Up: Compensation Packages')]:
        assert dom in left[tid] and dom not in locks[tid], (tid, dom)
    assert "${t.left_out.map(esc)" in VIEW  # left-out locks reach the page
