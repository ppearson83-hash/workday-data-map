-- STUB (FIN-007): stands in for PSA-005 until PSA publishes approved invoices itself. Not part of the schema; load it
-- after blueprint/finance/schema.sql only for tests and demos. It owns no table and no core migration: it only builds
-- the event PSA-005 will send and hands it to Finance's one intake, fin_accept_subledger_event. When PSA-005 lands,
-- PSA's billing service calls fin_accept_subledger_event with the same envelope and this file is deleted.
--
-- The envelope PSA-005 is expected to send (AI-005: CloudEvents 1.0):
--   {specversion '1.0', id <invoice uuid>, source '/psa/billing', type 'customer_invoice.approved',
--    subject 'invoice/<uuid>', time, data {company_code, accounting_date, currency, memo,
--    document {kind 'customer_invoice', id, number}, party {kind 'customer', code}, total,
--    lines [{amount, category, description, dimensions {project, cost_center}}]}}

create or replace function fin_stub_psa_invoice_event(p_invoice uuid, p_number text, p_company_code text, p_date date,
                                                      p_customer_code text, p_lines jsonb) returns uuid
language plpgsql volatile as $$
begin
  return fin_accept_subledger_event(jsonb_build_object(
    'specversion', '1.0', 'id', p_invoice::text, 'source', '/psa/billing', 'type', 'customer_invoice.approved',
    'subject', 'invoice/' || p_invoice, 'time', now(),
    'data', jsonb_build_object('company_code', p_company_code, 'accounting_date', p_date,
                               'currency', (select base_currency from company where code = p_company_code),
                               'memo', 'Customer invoice ' || p_number,
                               'document', jsonb_build_object('kind', 'customer_invoice', 'id', p_invoice, 'number', p_number),
                               'party', jsonb_build_object('kind', 'customer', 'code', p_customer_code),
                               'lines', p_lines)));
end $$;
comment on function fin_stub_psa_invoice_event(uuid, text, text, date, text, jsonb) is 'STUB for PSA-005 (FIN-007): builds the customer_invoice.approved event PSA will send. Tests and demos only.';
revoke execute on function fin_stub_psa_invoice_event(uuid, text, text, date, text, jsonb) from public;
