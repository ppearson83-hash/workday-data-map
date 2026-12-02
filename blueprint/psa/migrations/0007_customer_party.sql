-- PSA migration 0007 (PSA-020): PSA customers point at the shared core party (FIN-005, core migration 0016).
-- Every psa.customer row now names exactly one core party with the customer role, so a project, its time and a Finance
-- customer invoice (document.party_id) join on the same id with no name matching. psa.customer stays as PSA's
-- account record (category, billing contact, notes) until the keys that point at it move to party
-- (fk_targets.csv); the party fields it repeats (name, status, tax_id, default_currency, payment_terms_days) are
-- copied to the party whenever PSA writes them, so the two never disagree.
-- party is deny-by-default (row-level security forced, no policy until SEC-005), so the copy runs as the migration
-- owner (SECURITY DEFINER, which is a BYPASSRLS role as blueprint/core/migrate.sh requires).

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

CREATE SEQUENCE customer_party_number_seq;

ALTER TABLE customer ADD COLUMN party_id uuid UNIQUE REFERENCES party(id);
COMMENT ON COLUMN customer.party_id IS 'The core party this customer is (roles include customer). Name, status, tax id, currency and terms are copied to it.';

-- Write (or update) the customer's party, and return its id.
CREATE FUNCTION sync_customer_party(c customer) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid := c.party_id;
BEGIN
  IF pid IS NULL THEN
    INSERT INTO party (party_number, name, roles, status, tax_id, default_currency, payment_terms_days)
    VALUES ('C-P' || lpad(nextval('customer_party_number_seq')::text, 6, '0'), c.name, ARRAY['customer'], c.status,
            c.tax_id, c.default_currency, c.payment_terms_days)
    RETURNING id INTO pid;
  ELSE
    UPDATE party SET name = c.name, status = c.status, tax_id = c.tax_id, default_currency = c.default_currency,
           payment_terms_days = c.payment_terms_days,
           roles = CASE WHEN 'customer' = ANY (roles) THEN roles ELSE roles || ARRAY['customer'] END
     WHERE id = pid;
    IF NOT FOUND THEN RAISE EXCEPTION 'customer % names party %, which does not exist', c.id, pid USING ERRCODE = '23503'; END IF;
  END IF;
  RETURN pid;
END $$;
REVOKE ALL ON FUNCTION sync_customer_party(customer) FROM PUBLIC;

CREATE FUNCTION apply_customer_party() RETURNS trigger
  LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  NEW.party_id := sync_customer_party(NEW);
  RETURN NEW;
END $$;
CREATE TRIGGER trg_customer_party BEFORE INSERT OR UPDATE OF name, status, tax_id, default_currency, payment_terms_days, party_id
  ON customer FOR EACH ROW EXECUTE FUNCTION apply_customer_party();

-- Carry existing customers over: each gets its own party.
UPDATE customer SET party_id = NULL WHERE party_id IS NULL;
ALTER TABLE customer ALTER COLUMN party_id SET NOT NULL;

-- One way to read it: each customer with its party, for joins to Finance documents.
CREATE VIEW v_customer_party WITH (security_invoker = true) AS
  SELECT c.id AS customer_id, c.party_id, p.party_number, p.name, p.roles, p.status
  FROM customer c JOIN party p ON p.id = c.party_id;
COMMENT ON VIEW v_customer_party IS 'PSA-020: each PSA customer and the core party it is.';
GRANT SELECT ON v_customer_party TO core_app;
