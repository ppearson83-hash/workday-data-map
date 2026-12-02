-- PSA migration 0008 (PSA-021): PSA keys point at the core party directly, and the transitional psa.customer goes.
-- PSA-020 gave every psa.customer a party (customer.party_id). Here each key that named a customer
-- (customer_contract.customer_id and bill_to_customer_id, opportunity.customer_id, project.customer_id,
-- invoice.customer_id) is rewritten to that party's id and re-pointed at core party, so a project, its contract and
-- its invoices name the same row Finance does. The PSA-only account fields (category, billing contact, notes,
-- attributes) move to customer_account, keyed by party. Name, status, tax id, currency and terms are party's.
-- The column names stay customer_id: the value is a party with the customer role.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE TABLE customer_account (
  party_id        uuid PRIMARY KEY REFERENCES party(id),
  category        text,
  billing_email   text,
  billing_address jsonb,
  notes           text,                              -- EMBED: account context for AI assistants
  attributes      jsonb NOT NULL DEFAULT '{}',
  created_at      timestamptz NOT NULL DEFAULT now(),
  updated_at      timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE customer_account IS 'PSA-only facts about a customer, keyed by the core party (PSA-021): category, billing contact, notes. Workday: customer (PSA columns), customer_category.';
CREATE TRIGGER trg_customer_account_updated BEFORE UPDATE ON customer_account FOR EACH ROW EXECUTE FUNCTION set_updated_at();
ALTER TABLE customer_account ENABLE ROW LEVEL SECURITY;
ALTER TABLE customer_account FORCE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE ON customer_account TO core_app;

INSERT INTO customer_account (party_id, category, billing_email, billing_address, notes, attributes, created_at, updated_at)
SELECT party_id, category, billing_email, billing_address, notes, attributes, created_at, updated_at FROM customer;

-- Re-point each key: drop its constraint, rewrite customer ids to party ids, add the constraint on party.
DO $$
DECLARE k record; con text;
BEGIN
  FOR k IN SELECT * FROM (VALUES ('customer_contract', 'customer_id'), ('customer_contract', 'bill_to_customer_id'),
                                 ('opportunity', 'customer_id'), ('project', 'customer_id'), ('invoice', 'customer_id')) v(t, c)
  LOOP
    FOR con IN SELECT k2.conname FROM pg_constraint k2 JOIN pg_attribute a ON a.attrelid = k2.conrelid AND a.attnum = k2.conkey[1]
                WHERE k2.conrelid = format('psa.%I', k.t)::regclass AND k2.contype = 'f' AND a.attname = k.c
    LOOP
      EXECUTE format('ALTER TABLE psa.%I DROP CONSTRAINT %I', k.t, con);
    END LOOP;
    EXECUTE format('UPDATE psa.%I x SET %I = c.party_id FROM psa.customer c WHERE c.id = x.%I', k.t, k.c, k.c);
    EXECUTE format('ALTER TABLE psa.%I ADD CONSTRAINT %I FOREIGN KEY (%I) REFERENCES party(id)', k.t, k.t || '_' || k.c || '_party_fkey', k.c);
  END LOOP;
END $$;

-- Notes and embeddings name their record by (entity_type, entity_id); a customer's now name its party.
UPDATE note n SET entity_id = c.party_id FROM customer c WHERE n.entity_type = 'customer' AND n.entity_id = c.id;
UPDATE ai_embedding e SET entity_id = c.party_id FROM customer c WHERE e.entity_type = 'customer' AND e.entity_id = c.id;

DROP VIEW v_customer_party;
DROP TRIGGER trg_customer_party ON customer;
DROP FUNCTION apply_customer_party();
DROP FUNCTION customer_party_write(text, customer, text[]);
DROP TABLE customer;
DROP SEQUENCE customer_party_number_seq;

-- Each customer: a party with the customer role or a PSA account, and its PSA account facts. A party Finance later
-- takes the customer role off stays listed while PSA holds an account for it (has_customer_role shows the change).
CREATE VIEW v_customer WITH (security_invoker = true) AS
  SELECT p.id, p.party_number, p.name, p.status, p.tax_id, p.default_currency, p.payment_terms_days,
         'customer' = ANY (p.roles) AS has_customer_role,
         a.category, a.billing_email, a.billing_address, a.notes, coalesce(a.attributes, '{}') AS attributes
  FROM party p LEFT JOIN customer_account a ON a.party_id = p.id
  WHERE 'customer' = ANY (p.roles) OR a.party_id IS NOT NULL;
COMMENT ON VIEW v_customer IS 'PSA-021: customers are core parties with the customer role or a PSA account (customer_account), with their PSA account facts.';
GRANT SELECT ON v_customer TO core_app;
