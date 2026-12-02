# Finance control tests (FIN-018)

`test_finance_controls.py` loads the shared core and `blueprint/finance/schema.sql` into an empty Postgres and tries to break
the books. It needs `PGHOST` (and is skipped without it); the `blueprint-schemas` workflow runs it.

    PGHOST=127.0.0.1 PGUSER=postgres python -m pytest blueprint/finance/tests -q

## Holes closed (CFO-17)

| # | Hole in the published schema | Fix in `schema.sql` | Test |
|---|---|---|---|
| 1 | Nothing forced debits to equal credits | `journal_balanced` / `journal_line_balanced` constraint triggers, checked at commit; at least two lines; no negative or zero lines | `test_unbalanced_journal_is_refused`, `test_balanced_journal_posts` |
| 2 | Nothing stopped posting to a closed period | `journal_period_check`: period must be open or closing, of the same company, with the accounting date inside it | `test_journal_in_closed_period_is_refused` |
| 3 | Lines could be added to a journal posted earlier | `journal_line_same_transaction`: lines go in with their journal | `test_lines_added_later_to_a_journal_are_refused` |
| 4 | Immutability was `do instead nothing` on journal_line only, so an edit silently changed zero rows and journal itself could change | `fin_refuse_change` triggers on update, delete and truncate of journal and journal_line, for every role | `test_posted_rows_cannot_change`, `test_posted_rows_cannot_be_truncated`, `test_application_role_with_full_grants_still_cannot_change_posted_rows` |
| 5 | Corrections had no rule | `reverses_journal_id` is unique: a journal is reversed once, by a new journal | `test_correction_is_a_reversing_journal` |
| 6 | Actor type defaulted to 'human' on journals and documents and 'agent' on bank matches | No default on `journal.posted_by_type`, `document.created_by_type`, `reconciliation_match.matched_by_type`; an insert that omits one fails | `test_actor_type_has_no_default`, `test_document_without_actor_type_is_refused` |
| 7 | An agent's bank match could count as confirmed with `confirmed_by` null | `reconciliation_match.status`; confirmed needs a confirmer, a time, and a human when an agent matched; the matcher can't confirm their own match | `test_agent_match_needs_a_confirmer` |
| 8 | `payment.state` and `document.state` were free text | Check constraints listing the states | `test_states_accept_only_listed_values` |
| 9 | Supplier bank details had no validity dates, approver or history | Validity dates, `created_by`, `approved_by` (not the creator); a change to the details clears the approval; every earlier version goes to the append-only `party_bank_account_history`, which has the same access as the live table (row-level security on, nothing granted) | `test_bank_details_carry_dates_approver_and_history`, `test_bank_history_has_the_same_access_as_bank_details`, `test_application_role_change_to_bank_details_still_writes_history` |

Against the schema as published before this change, 15 of 17 tests failed (the output is in the pull request).

## Limits

- A superuser, or the table owner, can disable triggers. Applications connect as a role granted only the rights they
  need (SEC-001), never as the owner.
- A journal and its lines must be inserted in one transaction with no savepoint between them.
- `kb/snapshot/finance/data_model/postgres_schema.sql` already differed from this file before FIN-018 (the shared
  core took currency, company and outbox in HR-001). Re-syncing the KB copy is for the data-map module.
