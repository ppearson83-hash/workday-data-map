"""Control tests for the published Finance schema (FIN-018, holes listed in CFO-17).

Loads the shared core (blueprint/core) and blueprint/finance/schema.sql into an empty Postgres and tries to break
the books: an unbalanced journal, a journal in a closed period, an edited or deleted posted row, an actor type
filled in by a default, an agent's bank match counted as confirmed with nobody confirming it, a free-text state,
and a bank account changed with no approver or history. Each test names the hole it closes.

Needs a Postgres 14+ server with pgcrypto and btree_gist, reached through PGHOST/PGPORT/PGUSER/PGPASSWORD, and a user
that can create databases. Skipped when PGHOST is not set (the pipeline job has no Postgres); the blueprint-schemas
workflow runs them.
    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/finance/tests -q
"""
import os
import subprocess
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CORE = os.path.join(ROOT, 'blueprint', 'core')
SCHEMA = os.path.join(ROOT, 'blueprint', 'finance', 'schema.sql')
pytestmark = pytest.mark.skipif(not os.environ.get('PGHOST'), reason='needs a Postgres server (set PGHOST)')


def run(*cmd, check=True, stdin=None):
    r = subprocess.run(list(cmd), capture_output=True, text=True, input=stdin)
    if check and r.returncode:
        raise AssertionError(f'{" ".join(cmd)} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}')
    return r


class DB:
    def __init__(self, name):
        self.name = name

    def sql(self, q, check=True):
        return run('psql', '-X', '-q', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-d', self.name, check=check, stdin=q)

    def val(self, q):
        return self.sql(q).stdout.strip()

    def fails(self, q):
        """True when the statement block raises an error (not merely changes zero rows)."""
        return self.sql(q, check=False).returncode != 0


@pytest.fixture(scope='module')
def db():
    name = f'fin_controls_{uuid.uuid4().hex[:10]}'
    run('psql', '-X', '-q', '-d', 'postgres', '-c', f'create database {name}')
    try:
        d = DB(name)
        run(os.path.join(CORE, 'migrate.sh'), '-d', name)
        run('psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-d', name, '-f', SCHEMA)
        d.sql("""
          insert into currency (code, name) values ('ZZT', 'Test currency') on conflict do nothing;
          insert into company (id, code, name, base_currency)
            values ('00000000-0000-0000-0000-0000000000c1', 'FIN018', 'Control test company', 'ZZT');
          insert into fiscal_year (id, company_id, code, starts_on, ends_on)
            values ('00000000-0000-0000-0000-0000000000f1', '00000000-0000-0000-0000-0000000000c1', 'FY2026', '2026-01-01', '2026-12-31');
          insert into fiscal_period (id, company_id, fiscal_year_id, year, period, starts_on, ends_on, status) values
            ('00000000-0000-0000-0000-0000000000a1', '00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000f1', 2026, 11, '2026-11-01', '2026-11-30', 'open'),
            ('00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000f1', 2026, 10, '2026-10-01', '2026-10-31', 'closed');
          insert into ledger_account (id, code, name, account_type, valid_from) values
            ('00000000-0000-0000-0000-0000000000d1', 'T1000', 'Test cash', 'asset', '2000-01-01'),
            ('00000000-0000-0000-0000-0000000000d2', 'T4000', 'Test revenue', 'revenue', '2000-01-01');
          insert into party (id, party_number, name, roles) values ('00000000-0000-0000-0000-0000000000e1', 'S-TEST', 'Test supplier', '{supplier}');
          insert into bank_account (id, company_id, name, currency)
            values ('00000000-0000-0000-0000-0000000000b1', '00000000-0000-0000-0000-0000000000c1', 'Test bank', 'ZZT');
        """)
        yield d
    finally:
        run('psql', '-X', '-q', '-d', 'postgres', '-c', f'drop database if exists {name} with (force)', check=False)


CO, OPEN, CLOSED, CASH, REV = ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a1',
                               '00000000-0000-0000-0000-0000000000a2', '00000000-0000-0000-0000-0000000000d1',
                               '00000000-0000-0000-0000-0000000000d2')


def journal(period=OPEN, debit=100, credit=100, jid=None, extra=''):
    """A whole journal posted in one transaction: header and two lines."""
    jid = jid or str(uuid.uuid4())
    return f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type{', ' + extra.split('=')[0] if extra else ''})
        values ('{jid}', '{CO}', '{period}', 'manual',
                (select starts_on from fiscal_period where id = '{period}'), 'human'{', ' + extra.split('=')[1] if extra else ''});
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
        ('{jid}', '{CASH}', {debit}, 0, 'ZZT', {debit}),
        ('{jid}', '{REV}', 0, {credit}, 'ZZT', {-credit});
      commit;"""


def posted(db):
    jid = str(uuid.uuid4())
    db.sql(journal(jid=jid))
    return jid


# 1. Nothing forced debits to equal credits.
def test_unbalanced_journal_is_refused(db):
    assert db.fails(journal(debit=100, credit=90))


def test_balanced_journal_posts(db):
    jid = posted(db)
    assert db.val(f"select count(*) from journal_line where journal_id = '{jid}'") == '2'


# 2. Nothing stopped posting to a closed period.
def test_journal_in_closed_period_is_refused(db):
    assert db.fails(journal(period=CLOSED))


def test_lines_added_later_to_a_journal_are_refused(db):
    jid = posted(db)
    assert db.fails(f"""insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
      ('{jid}', '{CASH}', 5, 0, 'ZZT', 5), ('{jid}', '{REV}', 0, 5, 'ZZT', -5);""")


# 3. Immutability was 'do instead nothing' on journal_line only, so edits silently changed zero rows,
#    and journal itself could be edited or deleted.
@pytest.mark.parametrize('stmt', [
    "update journal_line set debit = debit + 1 where journal_id = '{j}'",
    "delete from journal_line where journal_id = '{j}'",
    "update journal set memo = 'edited' where id = '{j}'",
    "delete from journal where id = '{j}'",
])
def test_posted_rows_cannot_change(db, stmt):
    jid = posted(db)
    assert db.fails(stmt.format(j=jid)), 'expected an error, not zero rows changed'
    assert db.val(f"select count(*) from journal_line where journal_id = '{jid}'") == '2'


def test_posted_rows_cannot_be_truncated(db):
    assert db.fails('truncate journal_line')
    assert db.fails('truncate journal cascade')


def test_correction_is_a_reversing_journal(db):
    jid = posted(db)
    rid = str(uuid.uuid4())
    db.sql(f"""begin;
      insert into journal (id, company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type, reverses_journal_id)
        values ('{rid}', '{CO}', '{OPEN}', 'reversal', '2026-11-01', 'human', '{jid}');
      insert into journal_line (journal_id, ledger_account_id, debit, credit, currency, base_amount) values
        ('{rid}', '{CASH}', 0, 100, 'ZZT', -100), ('{rid}', '{REV}', 100, 0, 'ZZT', 100);
      commit;""")
    # A journal is reversed once.
    assert db.fails(f"""begin;
      insert into journal (company_id, fiscal_period_id, journal_source, accounting_date, posted_by_type, reverses_journal_id)
        values ('{CO}', '{OPEN}', 'reversal', '2026-11-01', 'human', '{jid}');
      commit;""")


# 4. Actor types were filled in by defaults ('human' on journals and documents, 'agent' on bank matches).
@pytest.mark.parametrize('table, column', [
    ('journal', 'posted_by_type'),
    ('document', 'created_by_type'),
    ('reconciliation_match', 'matched_by_type'),
])
def test_actor_type_has_no_default(db, table, column):
    default = db.val(f"""select coalesce(column_default, '') from information_schema.columns
                         where table_name = '{table}' and column_name = '{column}'""")
    assert default == '', f'{table}.{column} defaults to {default}'


def test_document_without_actor_type_is_refused(db):
    assert db.fails(f"""insert into document (doc_type, company_id, doc_date, currency, state)
                        values ('supplier_invoice', '{CO}', '2026-11-05', 'ZZT', 'draft')""")


# 5. An agent's bank match could count as confirmed with confirmed_by null.
def test_agent_match_needs_a_confirmer(db):
    db.sql("insert into bank_statement_line (id, bank_account_id, booked_on, amount) "
           "values ('00000000-0000-0000-0000-0000000000f1', '00000000-0000-0000-0000-0000000000b1', '2026-11-05', 100)")
    assert db.fails("""insert into reconciliation_match (statement_line_id, matched_by_type, confidence, status)
                       values ('00000000-0000-0000-0000-0000000000f1', 'agent', 0.990, 'confirmed')""")
    db.sql("""insert into reconciliation_match (statement_line_id, matched_by_type, confidence, status)
              values ('00000000-0000-0000-0000-0000000000f1', 'agent', 0.990, 'proposed')""")


# 6. payment.state and document.state were free text.
def test_states_accept_only_listed_values(db):
    assert db.fails(f"""insert into payment (bank_account_id, direction, amount, currency, payment_date, state)
                        values ('00000000-0000-0000-0000-0000000000b1', 'out', 10, 'ZZT', '2026-11-05', 'sent-ish')""")
    assert db.fails(f"""insert into document (doc_type, company_id, doc_date, currency, state, created_by_type)
                        values ('supplier_invoice', '{CO}', '2026-11-05', 'ZZT', 'approvedd', 'human')""")


# 7. Supplier bank details had no validity dates, history or approver.
def test_bank_details_carry_dates_approver_and_history(db):
    cols = set(db.val("""select string_agg(column_name, ',') from information_schema.columns
                         where table_name = 'party_bank_account'""").split(','))
    assert {'valid_from', 'valid_to', 'created_by', 'approved_by', 'approved_at'} <= cols
    creator, approver = str(uuid.uuid4()), str(uuid.uuid4())
    # The person who enters bank details cannot approve them.
    assert db.fails(f"""insert into party_bank_account (party_id, iban, created_by, approved_by, approved_at)
                        values ('00000000-0000-0000-0000-0000000000e1', 'GB00TEST', '{creator}', '{creator}', now())""")
    bid = db.val(f"""insert into party_bank_account (party_id, iban, created_by)
                     values ('00000000-0000-0000-0000-0000000000e1', 'GB00TEST', '{creator}') returning id""")
    db.sql(f"update party_bank_account set approved_by = '{approver}', approved_at = now() where id = '{bid}'")
    db.sql(f"update party_bank_account set iban = 'GB00CHANGED' where id = '{bid}'")
    # Changing the details clears the approval, and every earlier version is kept.
    assert db.val(f"select approved_by is null from party_bank_account where id = '{bid}'") == 't'
    assert int(db.val(f"select count(*) from party_bank_account_history where id = '{bid}'")) == 2
    assert db.fails(f"delete from party_bank_account_history where id = '{bid}'")
    # The actor comes from the session: an owner load has no signed-in person, and the login is recorded.
    assert db.val(f"select bool_and(changed_by is null and changed_by_role = session_user) from party_bank_account_history where id = '{bid}'") == 't'
    # The trigger function cannot be run on its own, and its search_path ends with pg_temp.
    assert db.val("select has_function_privilege('core_app', 'fin_bank_account_change()', 'execute')") == 'f'
    assert db.val("select array_to_string(proconfig, ';') like '%pg_temp' from pg_proc where proname = 'fin_bank_account_change'") == 't'


def test_application_role_with_full_grants_still_cannot_change_posted_rows(db):
    jid = posted(db)
    db.sql("""do $$ begin if not exists (select 1 from pg_roles where rolname = 'fin_test_app') then
                create role fin_test_app nologin; end if; end $$;
              grant select, insert, update, delete, truncate on journal, journal_line to fin_test_app;""")
    for stmt in (f"update journal_line set credit = credit where journal_id = '{jid}'",
                 f"delete from journal_line where journal_id = '{jid}'",
                 f"update journal set memo = 'edited' where id = '{jid}'",
                 "truncate journal_line"):
        assert db.fails(f'set role fin_test_app; {stmt};'), stmt


def test_bank_history_has_the_same_access_as_bank_details(db):
    # SEC-004: the class follows the data, so the history is no easier to read than the live table.
    rls = db.val("""select string_agg(relname || '=' || relrowsecurity, ',' order by relname) from pg_class
                    where relname in ('party_bank_account', 'party_bank_account_history')""")
    assert rls == 'party_bank_account=true,party_bank_account_history=true'
    grants = db.val("""select string_agg(t || ':' || coalesce(g, ''), ';' order by t) from (
                         select c.relname t, (select string_agg(grantee || '/' || privilege_type, ',' order by grantee, privilege_type)
                                              from information_schema.role_table_grants r
                                              where r.table_name = c.relname and grantee <> (select tableowner from pg_tables where tablename = c.relname)) g
                         from pg_class c where relname in ('party_bank_account', 'party_bank_account_history')) x""")
    live, hist = (part.split(':', 1)[1] for part in grants.split(';'))
    assert live == hist


def test_application_role_change_to_bank_details_still_writes_history(db):
    creator = str(uuid.uuid4())
    bid = db.val(f"""insert into party_bank_account (party_id, iban, created_by)
                     values ('00000000-0000-0000-0000-0000000000e1', 'GB00ROLE', '{creator}') returning id""")
    db.sql("""do $$ begin if not exists (select 1 from pg_roles where rolname = 'fin_test_ap') then
                create role fin_test_ap nologin; end if; end $$;
              grant select, update on party_bank_account to fin_test_ap;
              create policy fin_test_ap_all on party_bank_account to fin_test_ap using (true) with check (true);""")
    db.sql(f"set role fin_test_ap; update party_bank_account set iban = 'GB00ROLE2' where id = '{bid}';")
    assert db.val(f"select count(*) from party_bank_account_history where id = '{bid}'") == '1'
    assert db.fails(f"set role fin_test_ap; select * from party_bank_account_history;")
