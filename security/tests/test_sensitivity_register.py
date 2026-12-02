"""SEC-004 sensitivity register checks (run by pytest in CI)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('check_register', ROOT / 'security' / 'sensitivity' / 'check_register.py')
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)


def test_every_column_has_exactly_one_class():
    assert cr.check_columns() == []


def test_domain_crosswalk_is_complete_and_medical_domains_are_special_category():
    assert cr.check_domains() == []
    rows = cr.read(cr.HERE / 'domain_classes.csv')
    assert sum(r['kb'] == 'hr' for r in rows) == 438
    assert sum(r['kb'] == 'psa' for r in rows) == 90
    assert all(r['source'] == 'inferred' for r in rows), 'classes are inferred, never read from a tenant'


def test_a_new_column_without_a_class_fails_with_its_name(tmp_path):
    mig = tmp_path / '0099_test.sql'
    mig.write_text('alter table person add column shoe_size int;\ncreate table pet (id uuid primary key, person_id uuid, name text);\n')
    errs = cr.check_columns(extra=[mig])
    for col in ('core.person.shoe_size', 'core.pet.id', 'core.pet.person_id', 'core.pet.name'):
        assert any(e.startswith(col + ': column has no sensitivity class') for e in errs), col


def test_double_tags_and_stale_rows_fail(tmp_path):
    reg = (cr.HERE / 'register.csv').read_text().splitlines()
    dup = tmp_path / 'r.csv'
    dup.write_text('\n'.join(reg + [reg[1].replace(',public,', ',internal,'), 'core,gone,col,internal,x,y']) + '\n')
    errs = cr.check_columns(register=dup)
    assert any('tagged 2 times' in e for e in errs)
    assert any('core.gone.col: in register.csv but not in the schema' in e for e in errs)


def test_key_classes_hold():
    reg = {(r['area'], r['table'], r['column']): r['sensitivity_class'] for r in cr.read(cr.HERE / 'register.csv')}
    assert reg[('core', 'person_special_category', 'value')] == 'special_category'
    assert reg[('core', 'person_statutory', 'date_of_birth')] == 'statutory'
    assert reg[('core', 'person_statutory', 'legal_sex')] == 'statutory'
    assert ('core', 'person_sensitive', 'ethnicity') not in reg
    assert reg[('core', 'person_bank_account', 'iban')] == 'bank'
    assert reg[('finance', 'party_bank_account', 'account_number')] == 'bank'
    assert reg[('core', 'compensation', 'amount')] == 'compensation'
    assert reg[('core', 'person_identity', 'id_value')] == 'gov_id'
    assert reg[('core', 'person_contact', 'home_address')] == 'contact'


def test_parser_handles_renames_drops_quotes_strings_and_refuses_untyped_tables():
    import sys
    sys.path.insert(0, str(cr.HERE))
    import columns as C
    cols = {}
    C.columns_in("""create table t (id int, "Pay Rate" numeric default ')--x', b text check (b <> ')'), c int); -- it's a comment
alter table t rename column c to d; alter table t drop column b, add column e int;
create table u as select 1; create table v (like t); create temp table w (x int);""", cols)
    assert cols['t'] == ['id', 'pay rate', 'd', 'e']
    assert cols['u'][0].startswith('?create_table_as') and cols['v'][0].startswith('?like') and 'w' not in cols
    C.columns_in('create table gone (a int); create table gone2 (b int); drop table if exists gone, gone2 cascade;', cols)
    assert 'gone' not in cols and 'gone2' not in cols and 't' in cols
    C.columns_in('''create function f() returns void language sql as $$ select 1; drop table t; $$;
do $body$ begin drop table if exists t; end $body$; drop table archive.t;''', cols)
    assert cols['t'] == ['id', 'pay rate', 'd', 'e'], 'a drop inside a body, or of another schema\'s table, keeps t'
