-- PSA migration 0018 (PSA-014, first slice): draft contracts and rate cards as commands, activated by a person.
-- draft_contract takes a structured contract (customer, dates, lines, a rate card picked or written, the project it is
-- for) and shows it as a dry-run diff with every bill rate checked against the floor margin; applied, it writes the
-- contract as a draft with its lines on hold and nothing downstream: no project, no schedules, nothing a time entry
-- could be priced by. activate_contract is a billing admin, as a person and not the one who drafted it: it creates or
-- links the project, puts the lines live and generates their billing schedules. amend_contract shows what an
-- amendment does to the billing schedule, the revenue schedule, the forecast revenue and the budget before anything
-- changes, and applied it keeps the version it replaces readable as of its dates (get_contract). Reading a SOW
-- document into a draft is the next slice; this one is the structured command it will call.
--
-- Rules:
-- * Margin of a bill rate = (rate - the role band's default_cost_rate) / rate. The floor is the role's row in
--   contract_margin_floor, else the default row (30%). Rates under the floor are flagged with the computed margin;
--   they do not block a draft (a person decides at activation, and the flag is in the contract.activated event).
-- * A draft can be written by a billing admin or a project manager, or by their agent. Activation and applying an
--   amendment are a billing admin who is not the drafter (activation) or the project's manager (amendment), never an
--   agent: they change what a customer is billed.
-- * A project manager drafts only for a project they run, names only themselves to manage a new one, and picks only a
--   rate card already used on a project they run; a billing admin may name any. Missing and not-yours get one refusal.
-- * A rate card the draft writes is created at activation, never by the draft.
-- * A rate change never starts on or before time already invoiced on that line.
-- * Draft lines are on hold with no project, so billable_rate_for (active time-and-materials lines on the project)
--   and the schedule engine (live lines on approved contracts) cannot see them.
-- * A rate change in an amendment never rewrites a rate card another contract may use: from the effective date it
--   ends the time-and-materials line and starts a new one on a new rate card, so time before that date keeps its rate.
-- * Line amount changes on scheduled lines go through amend_line_amount (PSA-007), which re-projects only installments
--   not yet due. Non-standard terms (caps, holdbacks, acceptance clauses) are kept as data and listed in every diff.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

ALTER TABLE customer_contract
  ADD COLUMN drafted_by uuid REFERENCES person(id),
  ADD COLUMN drafted_via_agent text,
  ADD COLUMN activated_by uuid REFERENCES person(id),
  ADD COLUMN activated_at timestamptz;
COMMENT ON COLUMN customer_contract.drafted_by IS 'PSA-014: the person who drafted the contract (or whose agent did).';
COMMENT ON COLUMN customer_contract.drafted_via_agent IS 'PSA-014: the agent that drafted it, if one did.';
COMMENT ON COLUMN customer_contract.activated_by IS 'PSA-014: the billing admin who activated it.';
COMMENT ON COLUMN customer_contract.activated_at IS 'PSA-014: when it was activated.';

CREATE TABLE contract_margin_floor (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_role_id  uuid UNIQUE REFERENCES project_role(id) ON DELETE CASCADE,
  pct              numeric(5,1) NOT NULL CHECK (pct >= 0 AND pct < 100),
  set_by           uuid REFERENCES person(id),
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX ux_contract_margin_floor_default ON contract_margin_floor ((true)) WHERE project_role_id IS NULL;
COMMENT ON TABLE contract_margin_floor IS 'PSA-014: the lowest margin a bill rate may have before a draft or amendment flags it; the row with no role is the default.';
COMMENT ON COLUMN contract_margin_floor.id IS 'Row id.';
COMMENT ON COLUMN contract_margin_floor.project_role_id IS 'The role this floor is for; null for the default.';
COMMENT ON COLUMN contract_margin_floor.pct IS 'Floor margin in percent of the bill rate, at the role band''s standard cost.';
COMMENT ON COLUMN contract_margin_floor.set_by IS 'Who last set it; null for the shipped default.';
COMMENT ON COLUMN contract_margin_floor.created_at IS 'When the row was written.';
COMMENT ON COLUMN contract_margin_floor.updated_at IS 'When the row last changed.';
CREATE TRIGGER trg_contract_margin_floor_updated BEFORE UPDATE ON contract_margin_floor FOR EACH ROW EXECUTE FUNCTION set_updated_at();
INSERT INTO contract_margin_floor (project_role_id, pct) VALUES (NULL, 30);

CREATE TABLE contract_version (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  contract_id  uuid NOT NULL REFERENCES customer_contract(id) ON DELETE CASCADE,
  version      integer NOT NULL,
  valid_from   date,
  valid_to     date NOT NULL,
  snapshot     jsonb NOT NULL,
  replaced_by_amendment uuid REFERENCES contract_amendment(id),
  reason       text NOT NULL,
  amended_by   uuid REFERENCES person(id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (contract_id, version)
);
COMMENT ON TABLE contract_version IS 'PSA-014: a contract as it stood before an amendment (header, lines, rates), readable as of the dates it was in force. Append-only.';
COMMENT ON COLUMN contract_version.id IS 'Row id.';
COMMENT ON COLUMN contract_version.contract_id IS 'The contract.';
COMMENT ON COLUMN contract_version.version IS 'The contract version this snapshot is.';
COMMENT ON COLUMN contract_version.valid_from IS 'First day this version was in force (the contract''s effective date for version 1).';
COMMENT ON COLUMN contract_version.valid_to IS 'Last day it was in force: the day before the amendment that replaced it.';
COMMENT ON COLUMN contract_version.snapshot IS 'The contract, its lines and their rate cards as they stood.';
COMMENT ON COLUMN contract_version.replaced_by_amendment IS 'The amendment that replaced it.';
COMMENT ON COLUMN contract_version.reason IS 'Why it was amended.';
COMMENT ON COLUMN contract_version.amended_by IS 'The billing admin who applied the amendment.';
COMMENT ON COLUMN contract_version.created_at IS 'When the snapshot was taken.';
CREATE FUNCTION contract_version_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'contract_version is append-only: %', TG_OP USING ERRCODE = 'insufficient_privilege';
END $$;
CREATE TRIGGER trg_contract_version_fixed BEFORE UPDATE OR DELETE ON contract_version FOR EACH ROW EXECUTE FUNCTION contract_version_fixed();
CREATE TRIGGER trg_contract_version_no_truncate BEFORE TRUNCATE ON contract_version FOR EACH STATEMENT EXECUTE FUNCTION contract_version_fixed();

ALTER TABLE contract_margin_floor ENABLE ROW LEVEL SECURITY;
ALTER TABLE contract_version ENABLE ROW LEVEL SECURITY;
CREATE POLICY contract_margin_floor_read ON contract_margin_floor FOR SELECT TO core_app USING (core_person_id() IS NOT NULL);
GRANT SELECT ON contract_margin_floor TO core_app;
-- contract_version is read through get_contract only.

-- ---------------------------------------------------------------------------------------------------------------
CREATE FUNCTION contract_may_draft() RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT core_person_id() IS NOT NULL AND (core_has_role('billing_admin') OR core_has_role('project_manager'))
$$;

CREATE FUNCTION contract_floor_for(p_role uuid) RETURNS numeric
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce((SELECT pct FROM contract_margin_floor WHERE project_role_id = p_role),
                  (SELECT pct FROM contract_margin_floor WHERE project_role_id IS NULL))
$$;

-- Resolve [{"role": name | "project_role_id": id, "rate": n}] and check each rate against its floor.
CREATE FUNCTION contract_rate_check(p_rates jsonb) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE r jsonb; pr project_role; rate numeric; m numeric; fl numeric; out jsonb := '[]';
BEGIN
  IF p_rates IS NULL OR jsonb_typeof(p_rates) <> 'array' OR jsonb_array_length(p_rates) > 100 THEN
    RAISE EXCEPTION 'contract rates: give a list of up to 100 {"role", "rate"}' USING ERRCODE = '22023';
  END IF;
  FOR r IN SELECT value FROM jsonb_array_elements(p_rates) LOOP
    SELECT * INTO pr FROM project_role
     WHERE id = (r ->> 'project_role_id')::uuid OR (r ->> 'project_role_id' IS NULL AND name = r ->> 'role');
    IF NOT FOUND THEN
      RAISE EXCEPTION 'contract rates: no project role %', coalesce(r ->> 'project_role_id', r ->> 'role') USING ERRCODE = '22023';
    END IF;
    rate := (r ->> 'rate')::numeric;
    IF rate IS NULL OR rate <= 0 THEN
      RAISE EXCEPTION 'contract rates: % needs a rate above 0', pr.name USING ERRCODE = '22023';
    END IF;
    m := round(100 * (rate - coalesce(pr.default_cost_rate, 0)) / rate, 1);
    fl := contract_floor_for(pr.id);
    out := out || jsonb_build_object('project_role_id', pr.id, 'role', pr.name, 'rate', rate, 'cost_rate', pr.default_cost_rate,
                                     'margin_pct', m, 'floor_pct', fl, 'below_floor', m < fl);
  END LOOP;
  RETURN out;
END $$;

-- A contract as it stands: header, lines, and the rates of each line's rate card.
CREATE FUNCTION contract_snapshot(p_contract uuid) RETURNS jsonb
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT jsonb_build_object(
    'contract', to_jsonb(cc) - ARRAY['created_at', 'updated_at'],
    'lines', coalesce((SELECT jsonb_agg(jsonb_build_object(
               'line_number', cl.line_number, 'line_type', cl.line_type, 'project_id', cl.project_id, 'amount', cl.amount,
               'quantity', cl.quantity, 'unit_price', cl.unit_price, 'start_date', cl.start_date, 'end_date', cl.end_date,
               'status', cl.status, 'revenue_treatment', cl.revenue_treatment, 'rate_card_id', cl.rate_card_id,
               'rates', (SELECT jsonb_agg(jsonb_build_object('role', pr.name, 'rate', rl.rate) ORDER BY pr.name)
                           FROM rate_card_line rl JOIN project_role pr ON pr.id = rl.project_role_id
                          WHERE rl.rate_card_id = cl.rate_card_id AND rl.employment_id IS NULL))
               ORDER BY cl.line_number) FROM contract_line cl WHERE cl.contract_id = cc.id), '[]'))
    FROM customer_contract cc WHERE cc.id = p_contract
$$;

-- The project a contract is for: its lines' project once live, or the one named in the draft.
CREATE FUNCTION contract_project(p_contract uuid) RETURNS uuid
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT coalesce((SELECT cl.project_id FROM contract_line cl WHERE cl.contract_id = p_contract AND cl.project_id IS NOT NULL
                    ORDER BY cl.line_number LIMIT 1),
                  (SELECT id FROM project WHERE contract_id = p_contract LIMIT 1),
                  (SELECT (attributes #>> '{project,id}')::uuid FROM customer_contract WHERE id = p_contract))
$$;

-- ---------------------------------------------------------------------------------------------------------------
-- Draft a contract. Dry run by default: the diff, rates checked against the floor, nothing written.
--   {"name", "customer_id", "company_id", "currency", "effective_date", "end_date", "payment_terms_days", "po_number",
--    "terms_text", "project": {"id"} | {"new": {"code", "name", "manager_person_id", "billing_type", "start_date",
--    "end_date", "org_unit_id"}}, "rate_card": {"id"} | {"name", "valid_from", "rates": [{"role", "rate"}]},
--    "lines": [{"line_type", "amount", "quantity", "unit_price", "start_date", "end_date", "revenue_treatment",
--               "schedule_template", "milestones": [task ids]}],
--    "non_standard_terms": [{"kind": "cap" | "holdback" | "acceptance" | "other", "text"}]}
CREATE FUNCTION draft_contract(p_spec jsonb, p_apply boolean DEFAULT false) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); s jsonb := p_spec; l jsonb; n int := 0; rates jsonb := '[]'; rc rate_card;
        rc_id uuid; cid uuid; proj jsonb; pj project; lines jsonb := '[]'; terms jsonb := '[]'; t jsonb; total numeric := 0;
        cur char(3);
BEGIN
  IF NOT contract_may_draft() THEN
    RAISE EXCEPTION 'draft_contract: a billing admin or a project manager (or their agent)' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF jsonb_typeof(s) IS DISTINCT FROM 'object' OR coalesce(btrim(s ->> 'name'), '') = '' OR s ->> 'customer_id' IS NULL
     OR s ->> 'company_id' IS NULL OR s ->> 'effective_date' IS NULL THEN
    RAISE EXCEPTION 'draft_contract: give name, customer_id, company_id and effective_date' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM party WHERE id = (s ->> 'customer_id')::uuid) THEN
    RAISE EXCEPTION 'draft_contract: no customer %', s ->> 'customer_id' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM company WHERE id = (s ->> 'company_id')::uuid) THEN
    RAISE EXCEPTION 'draft_contract: no company %', s ->> 'company_id' USING ERRCODE = '22023';
  END IF;
  cur := coalesce(s ->> 'currency', (SELECT base_currency FROM company WHERE id = (s ->> 'company_id')::uuid));
  IF (s ->> 'end_date')::date < (s ->> 'effective_date')::date THEN
    RAISE EXCEPTION 'draft_contract: the end date is before the effective date' USING ERRCODE = '22023';
  END IF;
  -- The project: an existing one for the same customer, or one to create on activation.
  proj := s -> 'project';
  IF proj ? 'id' THEN
    SELECT * INTO pj FROM project WHERE id = (proj ->> 'id')::uuid;
    -- One refusal for missing, another customer's, closed or not yours, so a draft says nothing about what exists.
    IF NOT FOUND OR pj.customer_id IS DISTINCT FROM (s ->> 'customer_id')::uuid OR pj.status IN ('closed', 'cancelled')
       OR NOT (core_has_role('billing_admin') OR runs_project(pj.id)) THEN
      RAISE EXCEPTION 'draft_contract: no open project % of this customer that you run' , proj ->> 'id' USING ERRCODE = '22023';
    END IF;
    proj := jsonb_build_object('id', pj.id, 'code', pj.code, 'billing_type', pj.billing_type);
  ELSIF proj ? 'new' THEN
    IF coalesce(proj #>> '{new,code}', '') = '' OR coalesce(proj #>> '{new,name}', '') = ''
       OR coalesce(proj #>> '{new,billing_type}', 'time_and_materials') NOT IN ('time_and_materials', 'fixed_fee', 'mixed') THEN
      RAISE EXCEPTION 'draft_contract: a new project needs a code, a name and a billing type (time_and_materials, fixed_fee or mixed)'
        USING ERRCODE = '22023';
    END IF;
    IF EXISTS (SELECT 1 FROM project WHERE code = proj #>> '{new,code}') THEN
      RAISE EXCEPTION 'draft_contract: project code % is taken', proj #>> '{new,code}' USING ERRCODE = '22023';
    END IF;
    -- A project manager names themselves to manage it; a billing admin names anyone. One refusal either way.
    IF proj #>> '{new,manager_person_id}' IS NOT NULL
       AND (NOT EXISTS (SELECT 1 FROM person WHERE id = (proj #>> '{new,manager_person_id}')::uuid)
            OR NOT (core_has_role('billing_admin') OR (proj #>> '{new,manager_person_id}')::uuid = me)) THEN
      RAISE EXCEPTION 'draft_contract: % is not someone you may name to manage the project (a project manager names themselves)',
        proj #>> '{new,manager_person_id}' USING ERRCODE = '22023';
    END IF;
  ELSE
    RAISE EXCEPTION 'draft_contract: name the project, {"id"} or {"new": {...}}' USING ERRCODE = '22023';
  END IF;
  -- The rate card: picked, or written here and checked against the floor.
  IF s #>> '{rate_card,id}' IS NOT NULL THEN
    SELECT * INTO rc FROM rate_card WHERE id = (s #>> '{rate_card,id}')::uuid;
    -- A billing admin picks any card; a project manager one already used on a project they run. One refusal.
    IF NOT FOUND OR NOT (core_has_role('billing_admin')
                         OR EXISTS (SELECT 1 FROM contract_line cl WHERE cl.rate_card_id = rc.id AND cl.project_id IS NOT NULL
                                       AND runs_project(cl.project_id))) THEN
      RAISE EXCEPTION 'draft_contract: no rate card % that you may use', s #>> '{rate_card,id}' USING ERRCODE = '22023';
    END IF;
    rates := contract_rate_check(coalesce((SELECT jsonb_agg(jsonb_build_object('project_role_id', rl.project_role_id, 'rate', rl.rate))
                                             FROM rate_card_line rl WHERE rl.rate_card_id = rc.id AND rl.project_role_id IS NOT NULL
                                              AND rl.employment_id IS NULL AND rl.unit = 'hour'), '[]'));
  ELSIF s -> 'rate_card' ? 'rates' THEN
    rates := contract_rate_check(s #> '{rate_card,rates}');
  END IF;
  -- Lines.
  IF jsonb_typeof(s -> 'lines') IS DISTINCT FROM 'array' OR jsonb_array_length(s -> 'lines') = 0 OR jsonb_array_length(s -> 'lines') > 50 THEN
    RAISE EXCEPTION 'draft_contract: give 1 to 50 lines' USING ERRCODE = '22023';
  END IF;
  FOR l IN SELECT value FROM jsonb_array_elements(s -> 'lines') LOOP
    n := n + 1;
    IF l ->> 'line_type' NOT IN ('time_and_materials', 'fixed_fee', 'milestone', 'subscription', 'expense') THEN
      RAISE EXCEPTION 'draft_contract: line % has type %; use time_and_materials, fixed_fee, milestone, subscription or expense', n, l ->> 'line_type'
        USING ERRCODE = '22023';
    END IF;
    IF l ->> 'line_type' = 'time_and_materials' AND jsonb_array_length(rates) = 0 THEN
      RAISE EXCEPTION 'draft_contract: line % bills time and needs a rate card with rates', n USING ERRCODE = '22023';
    END IF;
    IF l ->> 'line_type' IN ('fixed_fee', 'milestone', 'subscription') AND ((l ->> 'amount') IS NULL OR (l ->> 'amount')::numeric < 0) THEN
      RAISE EXCEPTION 'draft_contract: line % (%) needs an amount', n, l ->> 'line_type' USING ERRCODE = '22023';
    END IF;
    IF l ->> 'schedule_template' IS NOT NULL AND NOT EXISTS (SELECT 1 FROM schedule_template WHERE code = l ->> 'schedule_template') THEN
      RAISE EXCEPTION 'draft_contract: line % names no schedule template %', n, l ->> 'schedule_template' USING ERRCODE = '22023';
    END IF;
    total := total + coalesce((l ->> 'amount')::numeric, 0);
    lines := lines || (l || jsonb_build_object('line_number', n, 'status', 'on_hold (until activated)'));
  END LOOP;
  FOR t IN SELECT value FROM jsonb_array_elements(coalesce(s -> 'non_standard_terms', '[]')) LOOP
    IF t ->> 'kind' NOT IN ('cap', 'holdback', 'acceptance', 'other') OR coalesce(btrim(t ->> 'text'), '') = '' THEN
      RAISE EXCEPTION 'draft_contract: a non-standard term has a kind (cap, holdback, acceptance or other) and its text' USING ERRCODE = '22023';
    END IF;
    terms := terms || jsonb_build_object('kind', t ->> 'kind', 'text', left(t ->> 'text', 2000), 'flagged', true);
  END LOOP;

  IF p_apply THEN
    -- A picked card goes on the lines now; a card the draft writes is created at activation, so a draft writes
    -- nothing to the shared rate cards and an abandoned draft leaves none behind.
    IF s #>> '{rate_card,id}' IS NOT NULL THEN
      rc_id := rc.id;
    END IF;
    INSERT INTO customer_contract (name, company_id, customer_id, status, currency, total_amount, effective_date, end_date,
                                   payment_terms_days, po_number, terms_text, version, drafted_by, drafted_via_agent, attributes)
    VALUES (s ->> 'name', (s ->> 'company_id')::uuid, (s ->> 'customer_id')::uuid, 'draft', cur, total,
            (s ->> 'effective_date')::date, (s ->> 'end_date')::date, (s ->> 'payment_terms_days')::int, s ->> 'po_number',
            s ->> 'terms_text', 1, me, core_via_agent(),
            jsonb_build_object('project', proj, 'non_standard_terms', terms, 'rate_check', rates,
                               'new_rate_card', CASE WHEN s #>> '{rate_card,id}' IS NULL AND jsonb_array_length(rates) > 0 THEN
                                 jsonb_build_object('name', coalesce(s #>> '{rate_card,name}', (s ->> 'name') || ' rates'),
                                                    'valid_from', coalesce((s #>> '{rate_card,valid_from}')::date, (s ->> 'effective_date')::date)) END))
    RETURNING id INTO cid;
    INSERT INTO contract_line (contract_id, line_number, line_type, project_id, rate_card_id, quantity, unit_price, amount,
                               revenue_treatment, start_date, end_date, status, attributes)
    SELECT cid, (x ->> 'line_number')::int, x ->> 'line_type', NULL,
           CASE WHEN x ->> 'line_type' = 'time_and_materials' THEN rc_id END,
           (x ->> 'quantity')::numeric, (x ->> 'unit_price')::numeric, (x ->> 'amount')::numeric, x ->> 'revenue_treatment',
           coalesce((x ->> 'start_date')::date, (s ->> 'effective_date')::date), coalesce((x ->> 'end_date')::date, (s ->> 'end_date')::date),
           'on_hold', jsonb_strip_nulls(jsonb_build_object('schedule_template', x ->> 'schedule_template', 'milestones', x -> 'milestones',
                                                           'revenue_template', x ->> 'revenue_template'))
      FROM jsonb_array_elements(lines) x;
    PERFORM core_insert_event('contract.draft_written', 'customer_contract', cid, (s ->> 'effective_date')::date,
      jsonb_build_object('name', s ->> 'name', 'lines', jsonb_array_length(lines), 'total_amount', total, 'currency', cur,
                         'below_floor', (SELECT coalesce(jsonb_agg(x), '[]') FROM jsonb_array_elements(rates) x WHERE (x ->> 'below_floor')::boolean),
                         'non_standard_terms', jsonb_array_length(terms)),
      NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  END IF;
  RETURN jsonb_build_object(
    'applied', p_apply, 'contract_id', cid, 'status', 'draft',
    'contract', jsonb_strip_nulls(jsonb_build_object('name', s ->> 'name', 'customer_id', s ->> 'customer_id', 'currency', cur,
                  'effective_date', s ->> 'effective_date', 'end_date', s ->> 'end_date', 'total_amount', total,
                  'payment_terms_days', s ->> 'payment_terms_days')),
    'project', proj, 'rate_card', CASE WHEN s #>> '{rate_card,id}' IS NOT NULL THEN jsonb_build_object('id', rc.id, 'name', rc.name)
                                       ELSE jsonb_build_object('new', true, 'written_at', 'activation') END,
    'rates', rates,
    'below_floor', (SELECT coalesce(jsonb_agg(x), '[]') FROM jsonb_array_elements(rates) x WHERE (x ->> 'below_floor')::boolean),
    'lines', lines, 'non_standard_terms', terms,
    'downstream', 'none until a billing admin activates it: no project is created or linked, lines stay on hold, no schedules');
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Activate a draft: a billing admin, as a person, who did not draft it.
CREATE FUNCTION activate_contract(p_contract uuid, p_signed date DEFAULT current_date) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); cc customer_contract; proj jsonb; pid uuid; cl contract_line; sched jsonb := '[]';
        sid uuid; ms uuid[]; new_rc uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT core_has_role('billing_admin') THEN
    RAISE EXCEPTION 'activate_contract: a billing admin, as a signed-in person (not an agent)' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract FOR UPDATE;
  IF NOT FOUND OR cc.status <> 'draft' THEN
    RAISE EXCEPTION 'activate_contract: % is not a draft', p_contract USING ERRCODE = '22023';
  END IF;
  IF cc.drafted_by = me THEN
    RAISE EXCEPTION 'activate_contract: someone other than the person who drafted it activates it' USING ERRCODE = 'insufficient_privilege';
  END IF;
  proj := cc.attributes -> 'project';
  IF proj ? 'new' THEN
    IF EXISTS (SELECT 1 FROM project WHERE code = proj #>> '{new,code}') THEN
      RAISE EXCEPTION 'activate_contract: project code % was taken since the draft', proj #>> '{new,code}' USING ERRCODE = '22023';
    END IF;
    INSERT INTO project (code, name, company_id, customer_id, contract_id, manager_person_id, org_unit_id, status, billing_type,
                         currency, start_date, end_date)
    VALUES (proj #>> '{new,code}', proj #>> '{new,name}', cc.company_id, cc.customer_id, cc.id,
            (proj #>> '{new,manager_person_id}')::uuid, (proj #>> '{new,org_unit_id}')::uuid, 'planned',
            coalesce(proj #>> '{new,billing_type}', 'time_and_materials'), cc.currency,
            coalesce((proj #>> '{new,start_date}')::date, cc.effective_date), coalesce((proj #>> '{new,end_date}')::date, cc.end_date))
    RETURNING id INTO pid;
  ELSE
    pid := (proj ->> 'id')::uuid;
    -- The draft was checked earlier: the project must still be this customer's and open.
    IF NOT EXISTS (SELECT 1 FROM project WHERE id = pid AND customer_id = cc.customer_id AND status NOT IN ('closed', 'cancelled')) THEN
      RAISE EXCEPTION 'activate_contract: the project is no longer an open project of this customer' USING ERRCODE = '22023';
    END IF;
    UPDATE project SET contract_id = cc.id, updated_at = now() WHERE id = pid AND contract_id IS NULL;
  END IF;
  IF cc.attributes ? 'new_rate_card' AND cc.attributes -> 'new_rate_card' <> 'null'::jsonb THEN
    INSERT INTO rate_card (name, currency, valid_from, attributes)
    VALUES (cc.attributes #>> '{new_rate_card,name}', cc.currency, (cc.attributes #>> '{new_rate_card,valid_from}')::date,
            jsonb_build_object('source', 'draft_contract', 'contract_id', cc.id))
    RETURNING id INTO new_rc;
    INSERT INTO rate_card_line (rate_card_id, project_role_id, rate)
    SELECT new_rc, (x ->> 'project_role_id')::uuid, (x ->> 'rate')::numeric FROM jsonb_array_elements(cc.attributes -> 'rate_check') x;
    UPDATE contract_line SET rate_card_id = new_rc WHERE contract_id = cc.id AND line_type = 'time_and_materials';
  END IF;
  UPDATE contract_line SET project_id = pid, status = 'active', updated_at = now() WHERE contract_id = cc.id;
  UPDATE customer_contract SET status = 'approved', signed_date = p_signed, activated_by = me, activated_at = now(),
         attributes = attributes || jsonb_build_object('project', jsonb_build_object('id', pid)), updated_at = now()
   WHERE id = cc.id;
  FOR cl IN SELECT * FROM contract_line WHERE contract_id = cc.id AND attributes ? 'schedule_template' ORDER BY line_number LOOP
    ms := coalesce((SELECT array_agg(x::uuid) FROM jsonb_array_elements_text(cl.attributes -> 'milestones') x), '{}');
    sid := generate_schedule('billing', cl.id, cl.attributes ->> 'schedule_template', cl.start_date, ms);
    sched := sched || jsonb_build_object('line_number', cl.line_number, 'kind', 'billing', 'schedule_id', sid);
    IF cl.attributes ? 'revenue_template' THEN
      sid := generate_schedule('revenue', cl.id, cl.attributes ->> 'revenue_template', cl.start_date, ms);
      sched := sched || jsonb_build_object('line_number', cl.line_number, 'kind', 'revenue', 'schedule_id', sid);
    END IF;
  END LOOP;
  PERFORM core_insert_event('contract.activated', 'customer_contract', cc.id, cc.effective_date,
    jsonb_build_object('project_id', pid, 'created_project', proj ? 'new', 'schedules', sched, 'drafted_by', cc.drafted_by,
                       'drafted_via_agent', cc.drafted_via_agent,
                       'below_floor', (SELECT coalesce(jsonb_agg(x), '[]') FROM jsonb_array_elements(coalesce(cc.attributes -> 'rate_check', '[]')) x
                                        WHERE (x ->> 'below_floor')::boolean),
                       'non_standard_terms', coalesce(cc.attributes -> 'non_standard_terms', '[]')),
    NULL, NULL, NULL, NULL, NULL, NULL, NULL);
  RETURN jsonb_build_object('contract_id', cc.id, 'status', 'approved', 'project_id', pid, 'schedules', sched);
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Amend a live contract. Dry run by default: the effect on billing and revenue schedules, forecast revenue and the
-- budget. Applied (a billing admin who is not the project's manager): the version it replaces is kept, readable as of
-- its dates through get_contract.
--   {"effective_date", "end_date", "lines": [{"line_number", "amount", "end_date"}],
--    "add_lines": [{"line_type", "amount", "start_date", "end_date", "revenue_treatment"}],
--    "rates": [{"role", "rate"}]}
CREATE FUNCTION amend_contract(p_contract uuid, p_changes jsonb, p_reason text, p_apply boolean DEFAULT false) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); cc customer_contract; pid uuid; eff date; c jsonb; cl contract_line; lines_out jsonb := '[]';
        sched jsonb; rates jsonb; old_rates jsonb; rate_out jsonb := '[]'; delta numeric := 0; plan jsonb; fc_before numeric := 0;
        fc_after numeric := 0; bv uuid; b record; prior date; aid uuid; snap jsonb; new_rc uuid; nxt int; tm contract_line;
        rx jsonb; adds jsonb;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'amend_contract: a signed-in person, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract FOR UPDATE;
  IF NOT FOUND OR cc.status <> 'approved' THEN
    RAISE EXCEPTION 'amend_contract: % is not a live contract (amend a draft by drafting it again)', p_contract USING ERRCODE = '22023';
  END IF;
  pid := contract_project(cc.id);
  IF pid IS NULL OR NOT billable_may(pid, 'hold') THEN
    RAISE EXCEPTION 'amend_contract: the project''s manager or a billing admin' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_apply AND (NOT core_has_role('billing_admin') OR EXISTS (SELECT 1 FROM project WHERE id = pid AND manager_person_id = me)) THEN
    RAISE EXCEPTION 'amend_contract: a billing admin who is not the project''s manager applies an amendment; the manager may preview it'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'amend_contract: give a reason' USING ERRCODE = '22023';
  END IF;
  IF jsonb_typeof(p_changes) IS DISTINCT FROM 'object' THEN
    RAISE EXCEPTION 'amend_contract: changes are an object' USING ERRCODE = '22023';
  END IF;
  eff := coalesce((p_changes ->> 'effective_date')::date, current_date);
  prior := coalesce((SELECT max(valid_to) FROM contract_version WHERE contract_id = cc.id), cc.effective_date - 1);
  IF eff <= prior OR eff < current_date - 31 OR eff > current_date + 366 THEN
    RAISE EXCEPTION 'amend_contract: an amendment takes effect after the last one, between 31 days ago and a year ahead' USING ERRCODE = '22023';
  END IF;
  snap := contract_snapshot(cc.id);

  -- Line amounts: scheduled lines through the schedule engine's own preview (billing and revenue).
  FOR c IN SELECT value FROM jsonb_array_elements(coalesce(p_changes -> 'lines', '[]')) LOOP
    SELECT * INTO cl FROM contract_line WHERE contract_id = cc.id AND line_number = (c ->> 'line_number')::int;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'amend_contract: no line %', c ->> 'line_number' USING ERRCODE = '22023';
    END IF;
    sched := NULL;
    IF c ? 'amount' THEN
      IF EXISTS (SELECT 1 FROM schedule WHERE contract_line_id = cl.id AND status = 'active') THEN
        sched := amend_line_amount(cl.id, (c ->> 'amount')::numeric, p_reason, false) -> 'schedules';
      END IF;
      delta := delta + (c ->> 'amount')::numeric - coalesce(cl.amount, 0);
    END IF;
    lines_out := lines_out || jsonb_strip_nulls(jsonb_build_object('line_number', cl.line_number, 'line_type', cl.line_type,
      'amount', jsonb_build_object('before', cl.amount, 'after', coalesce((c ->> 'amount')::numeric, cl.amount)),
      'end_date', jsonb_build_object('before', cl.end_date, 'after', coalesce((c ->> 'end_date')::date, cl.end_date)),
      'schedules', sched));
  END LOOP;
  adds := coalesce(p_changes -> 'add_lines', '[]');
  FOR c IN SELECT value FROM jsonb_array_elements(adds) LOOP
    IF c ->> 'line_type' NOT IN ('fixed_fee', 'milestone', 'subscription', 'expense') OR (c ->> 'amount') IS NULL THEN
      RAISE EXCEPTION 'amend_contract: an added line is fixed_fee, milestone, subscription or expense with an amount (rates change through "rates")'
        USING ERRCODE = '22023';
    END IF;
    delta := delta + (c ->> 'amount')::numeric;
  END LOOP;

  -- Rates: new rates from the effective date, checked against the floor, and what they do to the forecast revenue
  -- of the hours still planned from that date (PSA-009 plan).
  IF p_changes ? 'rates' THEN
    SELECT * INTO tm FROM contract_line WHERE contract_id = cc.id AND line_type = 'time_and_materials' AND status = 'active'
       AND (end_date IS NULL OR end_date >= eff) ORDER BY line_number DESC LIMIT 1;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'amend_contract: no live time-and-materials line to re-rate from %', eff USING ERRCODE = '22023';
    END IF;
    -- Invoiced time keeps the rate it was invoiced at: the new rate starts after the last invoiced day on the line.
    IF EXISTS (SELECT 1 FROM billable_transaction bt WHERE bt.contract_line_id = tm.id AND bt.status = 'invoiced' AND bt.txn_date >= eff) THEN
      RAISE EXCEPTION 'amend_contract: time on or after % on this line is already invoiced; re-rate from after %', eff,
        (SELECT max(bt.txn_date) FROM billable_transaction bt WHERE bt.contract_line_id = tm.id AND bt.status = 'invoiced')
        USING ERRCODE = '22023';
    END IF;
    rates := contract_rate_check(p_changes -> 'rates');
    old_rates := coalesce((SELECT jsonb_object_agg(rl.project_role_id::text, rl.rate) FROM rate_card_line rl
                            WHERE rl.rate_card_id = tm.rate_card_id AND rl.employment_id IS NULL AND rl.project_role_id IS NOT NULL), '{}');
    FOR rx IN SELECT value FROM jsonb_array_elements(rates) LOOP
      rate_out := rate_out || (rx || jsonb_build_object('before', (old_rates ->> (rx ->> 'project_role_id'))::numeric));
    END LOOP;
    plan := forecast_plan(pid, eff - 1);
    SELECT coalesce(sum(p.hours * coalesce((old_rates ->> p.project_role_id::text)::numeric, 0)), 0),
           coalesce(sum(p.hours * coalesce((SELECT (r ->> 'rate')::numeric FROM jsonb_array_elements(rates) r
                                              WHERE (r ->> 'project_role_id')::uuid = p.project_role_id),
                                           (old_rates ->> p.project_role_id::text)::numeric, 0)), 0)
      INTO fc_before, fc_after
      FROM jsonb_to_recordset(plan) AS p(project_role_id uuid, hours numeric);
  END IF;

  -- The budget in force: the contract change against its revenue line (an amendment does not change the budget; this
  -- shows what an amend_budget would need).
  bv := budget_version_as_of(pid, eff);
  SELECT bv2.version_no AS version, sum(l.amount) FILTER (WHERE l.measure = 'revenue') AS revenue,
         sum(l.amount) FILTER (WHERE l.measure = 'cost') AS cost, sum(l.amount) FILTER (WHERE l.measure = 'hours') AS hours
    INTO b FROM budget_version bv2 LEFT JOIN project_budget_line l ON l.budget_version_id = bv2.id WHERE bv2.id = bv
   GROUP BY bv2.version_no;

  IF p_apply THEN
    INSERT INTO contract_amendment (contract_id, amendment_number, amendment_type, effective_date, change_amount, description, snapshot)
    VALUES (cc.id, coalesce((SELECT max(amendment_number) FROM contract_amendment WHERE contract_id = cc.id), 0) + 1,
            'contract', eff, delta, p_reason, snap)
    RETURNING id INTO aid;
    INSERT INTO contract_version (contract_id, version, valid_from, valid_to, snapshot, replaced_by_amendment, reason, amended_by)
    VALUES (cc.id, cc.version, prior + 1, eff - 1, snap, aid, p_reason, me);
    FOR c IN SELECT value FROM jsonb_array_elements(coalesce(p_changes -> 'lines', '[]')) LOOP
      SELECT * INTO cl FROM contract_line WHERE contract_id = cc.id AND line_number = (c ->> 'line_number')::int;
      IF c ? 'amount' AND EXISTS (SELECT 1 FROM schedule WHERE contract_line_id = cl.id AND status = 'active') THEN
        PERFORM amend_line_amount(cl.id, (c ->> 'amount')::numeric, p_reason, true);
      ELSIF c ? 'amount' THEN
        UPDATE contract_line SET amount = (c ->> 'amount')::numeric, updated_at = now() WHERE id = cl.id;
      END IF;
      IF c ? 'end_date' THEN
        UPDATE contract_line SET end_date = (c ->> 'end_date')::date, updated_at = now() WHERE id = cl.id;
      END IF;
    END LOOP;
    nxt := coalesce((SELECT max(line_number) FROM contract_line WHERE contract_id = cc.id), 0);
    FOR c IN SELECT value FROM jsonb_array_elements(adds) LOOP
      nxt := nxt + 1;
      INSERT INTO contract_line (contract_id, line_number, line_type, project_id, amount, revenue_treatment, start_date, end_date, status)
      VALUES (cc.id, nxt, c ->> 'line_type', pid, (c ->> 'amount')::numeric, c ->> 'revenue_treatment',
              coalesce((c ->> 'start_date')::date, eff), coalesce((c ->> 'end_date')::date, cc.end_date), 'active');
    END LOOP;
    IF p_changes ? 'rates' THEN
      INSERT INTO rate_card (name, currency, valid_from, attributes)
      SELECT rc.name || ' from ' || eff, rc.currency, eff, jsonb_build_object('source', 'amend_contract', 'replaces', rc.id)
        FROM rate_card rc WHERE rc.id = tm.rate_card_id RETURNING id INTO new_rc;
      -- Every role of the old card, at its new rate where one is given.
      INSERT INTO rate_card_line (rate_card_id, project_role_id, rate)
      SELECT new_rc, rl.project_role_id,
             coalesce((SELECT (r ->> 'rate')::numeric FROM jsonb_array_elements(rates) r WHERE (r ->> 'project_role_id')::uuid = rl.project_role_id), rl.rate)
        FROM rate_card_line rl WHERE rl.rate_card_id = tm.rate_card_id AND rl.employment_id IS NULL AND rl.project_role_id IS NOT NULL;
      INSERT INTO rate_card_line (rate_card_id, project_role_id, rate)
      SELECT new_rc, (r ->> 'project_role_id')::uuid, (r ->> 'rate')::numeric FROM jsonb_array_elements(rates) r
       WHERE NOT EXISTS (SELECT 1 FROM rate_card_line rl WHERE rl.rate_card_id = new_rc AND rl.project_role_id = (r ->> 'project_role_id')::uuid);
      UPDATE contract_line SET end_date = eff - 1, updated_at = now() WHERE id = tm.id;
      nxt := nxt + 1;
      INSERT INTO contract_line (contract_id, line_number, line_type, project_id, rate_card_id, revenue_treatment, start_date, end_date, status)
      VALUES (cc.id, nxt, 'time_and_materials', tm.project_id, new_rc, tm.revenue_treatment, eff, coalesce((p_changes ->> 'end_date')::date, tm.end_date), 'active');
    END IF;
    IF p_changes ? 'end_date' THEN
      UPDATE contract_line SET end_date = (p_changes ->> 'end_date')::date, updated_at = now()
       WHERE contract_id = cc.id AND status = 'active' AND end_date IS NOT DISTINCT FROM cc.end_date;
    END IF;
    UPDATE customer_contract SET version = version + 1, end_date = coalesce((p_changes ->> 'end_date')::date, end_date),
           total_amount = coalesce(total_amount, 0) + delta, updated_at = now() WHERE id = cc.id;
    PERFORM core_insert_event('contract.amended', 'customer_contract', cc.id, eff,
      jsonb_build_object('version', cc.version + 1, 'change_amount', delta, 'amendment_id', aid, 'project_id', pid,
                         'below_floor', (SELECT coalesce(jsonb_agg(x), '[]') FROM jsonb_array_elements(coalesce(rates, '[]')) x WHERE (x ->> 'below_floor')::boolean)),
      jsonb_build_object('version', cc.version), NULL, p_reason, NULL, NULL, NULL, NULL);
  END IF;
  RETURN jsonb_build_object(
    'applied', p_apply, 'contract_id', cc.id, 'version', jsonb_build_object('before', cc.version, 'after', cc.version + 1),
    'effective_date', eff, 'change_amount', delta,
    'end_date', jsonb_build_object('before', cc.end_date, 'after', coalesce((p_changes ->> 'end_date')::date, cc.end_date)),
    'lines', lines_out, 'add_lines', adds,
    'rates', rate_out,
    'below_floor', (SELECT coalesce(jsonb_agg(x), '[]') FROM jsonb_array_elements(coalesce(rates, '[]')) x WHERE (x ->> 'below_floor')::boolean),
    'forecast_revenue', CASE WHEN p_changes ? 'rates' THEN jsonb_build_object('planned_from', eff, 'before', round(fc_before, 2),
                              'after', round(fc_after, 2), 'change', round(fc_after - fc_before, 2)) END,
    'budget', jsonb_build_object('version', b.version, 'revenue', b.revenue, 'cost', b.cost, 'hours', b.hours,
                                 'contract_change', delta,
                                 'revenue_if_amended', CASE WHEN b.revenue IS NOT NULL THEN b.revenue + delta END),
    'non_standard_terms', coalesce(cc.attributes -> 'non_standard_terms', '[]'),
    'keeps', format('version %s stays readable as of %s to %s (get_contract)', cc.version, prior + 1, eff - 1));
END $$;

-- A contract as it stood on a date: the version in force then, or the current one.
CREATE FUNCTION get_contract(p_contract uuid, p_as_of date DEFAULT current_date) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pid uuid := contract_project(p_contract); v contract_version; cc customer_contract;
BEGIN
  SELECT * INTO cc FROM customer_contract WHERE id = p_contract;
  IF NOT FOUND OR NOT (core_has_role('billing_admin') OR core_has_role('invoice_approver')
                       OR (pid IS NOT NULL AND billable_may(pid, 'read'))
                       OR (cc.status = 'draft' AND cc.drafted_by = core_person_id())) THEN
    RAISE EXCEPTION 'get_contract: no contract % that you bill or manage', p_contract USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO v FROM contract_version WHERE contract_id = p_contract AND p_as_of BETWEEN coalesce(valid_from, '-infinity') AND valid_to
   ORDER BY version LIMIT 1;
  IF FOUND THEN
    RETURN v.snapshot || jsonb_build_object('version', v.version, 'valid_from', v.valid_from, 'valid_to', v.valid_to, 'as_of', p_as_of);
  END IF;
  RETURN contract_snapshot(p_contract) || jsonb_build_object('version', cc.version, 'as_of', p_as_of,
    'valid_from', coalesce((SELECT max(valid_to) + 1 FROM contract_version WHERE contract_id = p_contract), cc.effective_date));
END $$;

-- Set the floor margin for a role, or the default with a null role: a billing admin, as a person.
CREATE FUNCTION set_contract_margin_floor(p_role uuid, p_pct numeric) RETURNS numeric
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); old numeric := contract_floor_for(p_role);
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL OR NOT core_has_role('billing_admin') THEN
    RAISE EXCEPTION 'set_contract_margin_floor: a billing admin, as a signed-in person' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_pct IS NULL OR p_pct < 0 OR p_pct >= 100 THEN
    RAISE EXCEPTION 'set_contract_margin_floor: a percent from 0 to under 100' USING ERRCODE = '22023';
  END IF;
  IF p_role IS NULL THEN
    UPDATE contract_margin_floor SET pct = p_pct, set_by = me WHERE project_role_id IS NULL;
  ELSE
    INSERT INTO contract_margin_floor (project_role_id, pct, set_by) VALUES (p_role, p_pct, me)
    ON CONFLICT (project_role_id) DO UPDATE SET pct = excluded.pct, set_by = excluded.set_by;
  END IF;
  PERFORM core_insert_event('contract.margin_floor_set', CASE WHEN p_role IS NULL THEN 'psa' ELSE 'project_role' END, p_role,
    current_date, jsonb_build_object('pct', p_pct), jsonb_build_object('pct', old), NULL, NULL, NULL, NULL, NULL, NULL);
  RETURN p_pct;
END $$;

REVOKE ALL ON FUNCTION contract_may_draft(), contract_floor_for(uuid), contract_rate_check(jsonb), contract_snapshot(uuid),
  contract_project(uuid), draft_contract(jsonb, boolean), activate_contract(uuid, date),
  amend_contract(uuid, jsonb, text, boolean), get_contract(uuid, date), set_contract_margin_floor(uuid, numeric),
  contract_version_fixed() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION draft_contract(jsonb, boolean), activate_contract(uuid, date), amend_contract(uuid, jsonb, text, boolean),
  get_contract(uuid, date), set_contract_margin_floor(uuid, numeric) TO core_app;

COMMENT ON FUNCTION draft_contract(jsonb, boolean) IS 'PSA-014: draft a contract with lines and a rate card; dry run by default with rates checked against the floor margin; nothing downstream until activated.';
COMMENT ON FUNCTION activate_contract(uuid, date) IS 'PSA-014: a billing admin who did not draft it activates a draft: creates or links the project, puts lines live, generates billing schedules.';
COMMENT ON FUNCTION amend_contract(uuid, jsonb, text, boolean) IS 'PSA-014: amend a live contract; the dry run shows the effect on billing and revenue schedules, forecast revenue and budget; applying keeps the prior version.';
COMMENT ON FUNCTION get_contract(uuid, date) IS 'PSA-014: a contract as it stood on a date (the version then in force).';
COMMENT ON FUNCTION set_contract_margin_floor(uuid, numeric) IS 'PSA-014: set the floor margin bill rates are checked against, for a role or the default.';
