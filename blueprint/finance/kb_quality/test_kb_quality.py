"""FIN-001 / FIN-002: the committed quality files equal a fresh build, and meet the acceptance criteria."""
import csv
import importlib.util
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
KB = REPO / 'kb' / 'snapshot' / 'finance'
spec = importlib.util.spec_from_file_location('kbq', Path(__file__).with_name('build.py'))
kbq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(kbq)

GENERATED = ('finance_coverage.csv', 'finance_coverage_summary.csv', 'finance_question_scores.csv')


def rows(name):
    return kbq.read(KB / 'quality' / name)


def test_committed_outputs_equal_a_fresh_build(tmp_path):
    kbq.main([str(KB), str(tmp_path)])
    for f in GENERATED:
        assert (tmp_path / f).read_bytes() == (KB / 'quality' / f).read_bytes(), f'{f} is stale: rerun build.py'


def test_coverage_has_every_table_and_matches_the_catalog():
    cov = {r['object_id']: r for r in rows('finance_coverage.csv')}
    tables = kbq.read(KB / 'data_model' / 'tables.csv')
    assert sum(1 for r in cov.values() if r['in_catalog'] == 'True') == len(tables) == 684
    for t, n in {'supplier_invoice_line': '318', 'bank_statement_line': '232', 'ledger_account': '23', 'fiscal_period': '7'}.items():
        assert cov[t]['column_count'] == n
    for t in tables:
        assert cov[t['table_id']]['is_stub'] == t['is_stub']
    for t in ('position_budget', 'bank_statement', 'intercompany_transaction', 'elimination_rule', 'fiscal_year', 'ledger_period_status'):
        assert cov[t]['is_stub'] == 'True'


def test_api_only_objects_and_verdicts():
    cov = {r['object_id']: r for r in rows('finance_coverage.csv')}
    for o in ('journal_entry', 'journal_line', 'ledger_balance', 'budget', 'payroll_result'):
        assert cov[o]['verdict'] == 'API-only' and cov[o]['operations'], o
    assert 'Financial_Management.Submit_Accounting_Journal' in cov['journal_entry']['operations']
    for r in cov.values():
        assert r['verdict'] in kbq.VERDICTS
        assert bool(r['close_gap']) == (r['verdict'] != 'catalog-backed'), r['object_id']


def test_summary_adds_up():
    cov = rows('finance_coverage.csv')
    summ = rows('finance_coverage_summary.csv')
    total = summ[-1]
    assert total['subdomain'] == 'TOTAL' and int(total['total']) == len(cov)
    assert sum(int(r['total']) for r in summ[:-1]) == len(cov)
    by = Counter(r['verdict'] for r in cov)
    assert {v: int(total[v.replace('-', '_').lower()]) for v in kbq.VERDICTS} == {v: by[v] for v in kbq.VERDICTS}


def test_question_set_and_scores():
    qs, sc = rows('finance_questions.csv'), rows('finance_question_scores.csv')
    assert len(qs) >= 40 and [q['q_id'] for q in qs] == [s['q_id'] for s in sc]
    assert set(q['process_group'] for q in qs) == set(kbq.GROUPS)
    gaps = {g['gap_id'] for g in rows('known_gaps.csv')}
    for s in sc:
        assert s['result'] in ('pass', 'fail')
        if s['result'] == 'fail':
            assert s['gap_ids'] and set(s['gap_ids'].split(' | ')) <= gaps, s['q_id']
        else:
            assert s['evidence'] and not s['missing']
