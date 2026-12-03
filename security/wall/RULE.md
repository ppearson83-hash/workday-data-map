# How we keep your most sensitive details away from AI

Some of what we hold about you is more sensitive than the rest:

- **Special-category details**: your ethnicity, disability, gender identity, and anything you write as the reason
  for time off (which can say something about your health).
- **Bank details**: the account your pay goes to.
- **ID details**: national insurance, passport and similar numbers.

Here is what we promise about them, and the automatic test that checks each promise every time the system changes.
If a test fails, the change cannot go live.

## 1. An AI assistant never reads them, even when it works for you

When an AI assistant acts for you or for your manager, it cannot read or change these details. This holds even
where you, or your manager, could read them yourselves. If you want an assistant to know something, you tell it.

- An assistant reads none of these details, even ones the person it works for can see:
  `test_an_agent_session_reads_no_walled_class_its_person_can`
- An assistant cannot change them: `test_an_agent_session_writes_no_walled_class`
- An assistant's connection is walled however it is set up: `test_a_core_agent_login_stays_walled_whatever_its_claims_say`
- The rule covers the history of past values too: `test_the_wall_reaches_the_definer_functions_and_history`
- Every way into these details goes through the rule: `test_no_open_definer_function_reads_a_walled_table_around_the_wall`
- Your pronouns are yours to set, and nobody else can set them for you. Colleagues see them only if you turn that on,
  and an assistant never sees them: `test_pronouns_are_the_persons_and_colleagues_see_them_only_when_shown`,
  `test_only_the_person_sets_their_pronouns`
- The faster way of checking who may see what keeps the rule too: `test_the_set_form_keeps_the_wall_for_every_kind_of_agent_session`

## 2. Your reason for time off stays between you and your approver

Your manager sees the reason you give when they approve your time off. Their assistant does not, and neither does
yours. The reason is not copied anywhere else an assistant could find it.

- A manager's assistant gets no reason, and asking for it is refused: `test_a_managers_agent_gets_no_leave_reason`
- Older requests are covered too: `test_old_leave_events_with_a_reason_are_closed_to_agents`

## 3. No report shows a group small enough to point to you

A report never shows a number below 5, or anything worked out from one, such as an average. Where hiding one small
number would still let someone work it out from the total, another number is hidden too.

- Small groups, and the groups that would give them away, are hidden:
  `test_small_cells_and_their_cover_are_suppressed`
- No report can be subtracted from its total to reveal a hidden group: `test_no_table_of_cells_can_be_differenced_back`
- The same holds for reports by a special category, and across two reports of the same people:
  `test_a_report_by_a_special_category_suppresses_and_cannot_be_differenced`
- Reports can only be grouped in approved ways: `test_a_report_dimension_must_be_one_of_the_list`

## 4. Bank and ID numbers are removed before anything reaches an AI model

As a second line of defence, bank and ID numbers are removed from anything our systems send to an AI model, even
if someone pastes one into a question. Our logs record only that something was removed, never what.

- Every bank and ID number format we know is removed: "every bank and national ID shape is removed and counted, and
  nothing of it is left" (redact.test.mjs)
- Ordinary text is left alone: "ordinary text, dates, money and ids are left alone" (redact.test.mjs)
- Whole conversations are checked, including what tools return: "a chat request is redacted all the way down, tool
  results included" (redact.test.mjs)
- Disguised numbers are caught too, including hidden characters, odd spacing and a number split across messages:
  "hidden, folded, re-spaced and split numbers are removed too" (redact.test.mjs)

## 5. These details are never used to train search or answers

Search and AI answers are built only from the published map and guides, never from data about people. Anything we
feed them is checked first, and these details are refused.

- A walled field, table or tenant data store is refused as an input:
  `test_an_embedding_input_naming_a_walled_column_table_or_store_is_refused`
- The check refuses when run as a command too: `test_the_cli_fails_on_a_walled_input`
- The list of protected details is complete: `test_the_walled_list_is_every_special_category_bank_and_id_column`
- A field named like a protected detail is always treated as one: `test_every_register_column_named_like_a_walled_value_is_walled`
- This page and the tests match: `test_the_employee_statement_names_tests_that_exist`

## The one exception

Checking that people are paid fairly (pay equity analysis) needs gender and pay together. It runs as its own
process, under its own rules, and only ever shows results for groups of 5 or more (SEC-021).

## Questions

If you think one of these promises has been broken, tell HR or the privacy officer.
