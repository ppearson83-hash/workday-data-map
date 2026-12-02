-- PSA migration 0007 (PSA-020): PSA customers point at the shared core party (FIN-005, core migration 0016).
-- Every psa.customer row names exactly one core party with the customer role, so a project, its time and a Finance
-- customer invoice (document.party_id) join on the same id with no name matching. psa.customer stays as PSA's
-- account record (category, billing contact, notes) until the keys that point at it move to party
-- (fk_targets.csv, ownership.csv).
--
-- Finance owns party, so party wins:
--   - a new customer with no party_id gets a new party from its own values (an unknown currency or negative terms
--     are left off the party rather than refusing the customer);
--   - a customer that names an existing party (a supplier becoming a customer) takes the party's name, tax id,
--     currency and terms, and the party gains the customer role; nothing on the party is overwritten;
--   - later, only the shared fields PSA actually changes are copied to the party, so a Finance edit to another field
--     is never undone, and a party Finance has blocked stays blocked;
--   - party_id cannot change after the customer is written.
-- party is deny-by-default (row-level security forced, no policy until SEC-005). The caller must be able to see a
-- party to name it (checked with the caller's rights); the writes to party run as the migration owner (SECURITY
-- DEFINER, a BYPASSRLS role as blueprint/core/migrate.sh requires).

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE SEQUENCE customer_party_number_seq;

ALTER TABLE customer ADD COLUMN party_id uuid UNIQUE REFERENCES party(id);
COMMENT ON COLUMN customer.party_id IS 'The core party this customer is (roles include customer). Set once; party is the record for name, tax id, currency and terms.';

-- The party writes, as the migration owner. op: 'create' (a new party), 'link' (adds the customer role to the
-- party the customer names), 'update' (copies the fields PSA changed). Returns the party id. (It returns a plain id,
-- not the party row type, so nothing in psa depends on the shape of core.party.)
CREATE FUNCTION customer_party_write(op text, c customer, changed text[] DEFAULT '{}')
  RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid; cur char(3);
BEGIN
  cur := (SELECT code FROM currency WHERE code = c.default_currency);
  IF op = 'create' THEN
    INSERT INTO party (party_number, name, roles, status, tax_id, default_currency, payment_terms_days)
    VALUES ('C-P' || lpad(nextval('customer_party_number_seq')::text, 6, '0'), c.name, ARRAY['customer'], c.status,
            c.tax_id, cur, CASE WHEN c.payment_terms_days >= 0 THEN c.payment_terms_days END)
    RETURNING id INTO pid;
  ELSIF op = 'link' THEN
    UPDATE party SET roles = roles || ARRAY['customer'] WHERE id = c.party_id AND NOT ('customer' = ANY (roles));
    pid := c.party_id;
  ELSIF op = 'update' THEN
    -- only for a customer that already names this party, so the function cannot be used to edit any other party
    IF NOT EXISTS (SELECT 1 FROM customer x WHERE x.id = c.id AND x.party_id = c.party_id) THEN
      RAISE EXCEPTION 'customer % does not name party %', c.id, c.party_id USING ERRCODE = '42501';
    END IF;
    UPDATE party SET
      name = CASE WHEN 'name' = ANY (changed) THEN c.name ELSE name END,
      status = CASE WHEN 'status' = ANY (changed) AND status <> 'blocked' THEN c.status ELSE status END,
      tax_id = CASE WHEN 'tax_id' = ANY (changed) THEN c.tax_id ELSE tax_id END,
      default_currency = CASE WHEN 'default_currency' = ANY (changed) THEN cur ELSE default_currency END,
      payment_terms_days = CASE WHEN 'payment_terms_days' = ANY (changed) AND c.payment_terms_days >= 0
                                THEN c.payment_terms_days ELSE payment_terms_days END
     WHERE id = c.party_id RETURNING id INTO pid;
  END IF;
  RETURN pid;
END $$;
REVOKE ALL ON FUNCTION customer_party_write(text, customer, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION customer_party_write(text, customer, text[]) TO core_app;

-- The trigger runs with the caller's rights, so naming a party the caller cannot see is refused.
CREATE FUNCTION apply_customer_party() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE p record; changed text[] := '{}';
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.party_id IS NULL THEN
      NEW.party_id := customer_party_write('create', NEW);
    ELSE
      SELECT name, tax_id, default_currency, payment_terms_days, status INTO p FROM party WHERE id = NEW.party_id;
      IF NOT FOUND THEN RAISE EXCEPTION 'party % does not exist or is not visible to you', NEW.party_id USING ERRCODE = '23503'; END IF;
      PERFORM customer_party_write('link', NEW);
      NEW.name := p.name; NEW.tax_id := p.tax_id;
      NEW.default_currency := coalesce(p.default_currency, NEW.default_currency);
      NEW.payment_terms_days := coalesce(p.payment_terms_days, NEW.payment_terms_days);
      IF p.status IN ('prospect', 'active', 'inactive') THEN NEW.status := p.status; ELSE NEW.status := 'inactive'; END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.party_id IS DISTINCT FROM OLD.party_id THEN
    RAISE EXCEPTION 'a customer''s party cannot change (customer %)', OLD.id USING ERRCODE = '23514';
  END IF;
  IF NEW.name IS DISTINCT FROM OLD.name THEN changed := changed || 'name'::text; END IF;
  IF NEW.status IS DISTINCT FROM OLD.status THEN changed := changed || 'status'::text; END IF;
  IF NEW.tax_id IS DISTINCT FROM OLD.tax_id THEN changed := changed || 'tax_id'::text; END IF;
  IF NEW.default_currency IS DISTINCT FROM OLD.default_currency THEN changed := changed || 'default_currency'::text; END IF;
  IF NEW.payment_terms_days IS DISTINCT FROM OLD.payment_terms_days THEN changed := changed || 'payment_terms_days'::text; END IF;
  IF cardinality(changed) > 0 THEN PERFORM customer_party_write('update', NEW, changed); END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_customer_party BEFORE INSERT OR UPDATE ON customer FOR EACH ROW EXECUTE FUNCTION apply_customer_party();

-- Carry existing customers over: each gets its own party. (The update trigger refuses party_id changes, so the
-- backfill calls the writer directly.)
ALTER TABLE customer DISABLE TRIGGER trg_customer_party;
UPDATE customer c SET party_id = customer_party_write('create', c) WHERE c.party_id IS NULL;
ALTER TABLE customer ENABLE TRIGGER trg_customer_party;
ALTER TABLE customer ALTER COLUMN party_id SET NOT NULL;

-- One way to read it: each customer with its party, for joins to Finance documents.
CREATE VIEW v_customer_party WITH (security_invoker = true) AS
  SELECT c.id AS customer_id, c.party_id, p.party_number, p.name, p.roles, p.status
  FROM customer c JOIN party p ON p.id = c.party_id;
COMMENT ON VIEW v_customer_party IS 'PSA-020: each PSA customer and the core party it is.';
GRANT SELECT ON v_customer_party TO core_app;
