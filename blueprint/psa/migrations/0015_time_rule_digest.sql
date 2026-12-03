-- PSA-019 (with AI-033): a weekly digest of the time each approver's team had approved by rule, with one action
-- (pull an entry back for a person to decide) and the state of the one kill switch.
--
--   * One kill switch (AI-033). time_approval_policy.switched_off can no longer be set: the only switch for rule
--     R-TIME-001 is the SEC-006 core switch (autonomy_switch: all, rule R-TIME-001 or a command that uses it), set
--     with core_set_autonomy_switch. time_policy_in_force reads only that.
--   * time_rule_digest(week, approver): per rule id and version, the count, hours and billable amount of entries the
--     rule approved for that approver in the week, and for each numeric threshold of the rule (the amount limit, the
--     daily hours limit, the planned hours) the three entries nearest it, chosen by fixed ordering (margin, then
--     date, then id), with no model. It is a read: it writes nothing and opens no task.
--   * pull_back_time(entry, reason, to): the approver (or the project's manager) asks for a person to decide an entry
--     the rule approved. It opens one approval task in the shared inbox for a named person, holds the entry's
--     billable row while it is looked at, and records who pulled it back and why. The rule's own records (its step,
--     time_approval row and time.approved_by_rule event) do not change. An invoiced entry, or one on a draft invoice,
--     cannot be pulled back and the refusal says so. When the person decides: approved releases the hold; returned
--     leaves the row on hold for a billing admin to write off, and the worker books a corrected entry.

DO $$ BEGIN PERFORM set_config('search_path', 'psa, ' || current_setting('search_path') || ', pg_temp', false); END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- AI-033: one switch.
UPDATE time_approval_policy SET switched_off = false WHERE switched_off;
ALTER TABLE time_approval_policy ADD CONSTRAINT time_approval_policy_one_switch CHECK (NOT switched_off);
COMMENT ON COLUMN time_approval_policy.switched_off IS 'Always false here (AI-033): the only kill switch for rule R-TIME-001 is the SEC-006 core switch (autonomy_switch, set with core_set_autonomy_switch); time_policy_in_force fills this in from it.';

CREATE OR REPLACE FUNCTION time_policy_in_force() RETURNS time_approval_policy
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
  p time_approval_policy;
BEGIN
  SELECT * INTO p FROM time_approval_policy WHERE command_id = 'psa/review_project_time';
  IF NOT FOUND THEN
    p := ROW('psa/review_project_time', 'draft_only', 'R-TIME-001', 1, '', 0, 'Project Manager', '', 0, true,
             now(), now())::time_approval_policy;
    RETURN p;
  END IF;
  p.switched_off := core_autonomy_off(p.command_id, p.rule_id, NULL, true) IS NOT NULL;
  RETURN p;
END $$;

-- The kill switch for time approval by rule: on (rule completions stopped) or off, which switch, since when and why.
CREATE FUNCTION time_rule_switch_state() RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE pol time_approval_policy := time_policy_in_force(); hit text; s autonomy_switch; last_on timestamptz;
BEGIN
  hit := core_autonomy_off(pol.command_id, pol.rule_id, NULL, true);
  IF hit IS NOT NULL THEN
    SELECT * INTO s FROM autonomy_switch WHERE scope || ':' || key = hit;
    RETURN jsonb_build_object('on', true, 'switch', hit, 'since', s.set_at, 'reason', s.reason,
      'text', format('The kill switch for time approval by rule is ON (%s) since %s: no time is approved by rule.',
                     hit, to_char(s.set_at, 'DD Mon YYYY HH24:MI')));
  END IF;
  -- Off: since the last time a matching switch was turned back on, if ever.
  SELECT max(set_at) INTO last_on FROM autonomy_switch
   WHERE NOT off AND (scope = 'all' OR (scope = 'rule' AND key = pol.rule_id)
                      OR (scope = 'command' AND key IN (SELECT command_id FROM autonomy_command WHERE rule_id = pol.rule_id)));
  RETURN jsonb_build_object('on', false, 'switch', NULL, 'since', last_on, 'policy_tier', pol.tier,
    'text', format('The kill switch for time approval by rule is OFF%s. %s',
                   CASE WHEN last_on IS NULL THEN ' (it has never been turned on)' ELSE ' since ' || to_char(last_on, 'DD Mon YYYY HH24:MI') END,
                   CASE WHEN pol.tier = 'rule_completed' THEN format('Rule %s may approve time.', pol.rule_id)
                        ELSE format('The policy is %s, so a person approves all time.', pol.tier) END));
END $$;

-- ---------------------------------------------------------------------------------------------------------------
-- Pull-backs.
CREATE TABLE time_pull_back (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  time_entry_id   uuid NOT NULL REFERENCES time_entry(id),
  pulled_by       uuid NOT NULL REFERENCES person(id),
  reason          text NOT NULL CHECK (length(btrim(reason)) >= 3),
  assigned_to     uuid NOT NULL REFERENCES person(id),
  bp_instance_id  uuid NOT NULL REFERENCES bp_instance(id),
  bp_task_id      uuid NOT NULL REFERENCES bp_task(id),
  held_billable_id uuid REFERENCES billable_transaction(id),
  outcome         text NOT NULL DEFAULT 'open' CHECK (outcome IN ('open', 'confirmed', 'returned')),
  decided_by      uuid REFERENCES person(id),
  decided_at      timestamptz,
  decision_comment text,
  created_at      timestamptz NOT NULL DEFAULT now(),
  CHECK ((outcome = 'open') = (decided_at IS NULL))
);
CREATE UNIQUE INDEX ux_time_pull_back_once ON time_pull_back (time_entry_id);
COMMENT ON TABLE time_pull_back IS 'PSA-019: an entry approved by rule that a person pulled back for a human decision: who, why, the inbox task, the billable row held meanwhile, and the outcome. The rule''s own step, approval row and event stay as they were. Workday: no catalog table (gap).';
COMMENT ON COLUMN time_pull_back.id IS 'Surrogate key.';
COMMENT ON COLUMN time_pull_back.time_entry_id IS 'The entry the rule approved. Pulled back at most once.';
COMMENT ON COLUMN time_pull_back.pulled_by IS 'The person who pulled it back.';
COMMENT ON COLUMN time_pull_back.reason IS 'Why, in their words.';
COMMENT ON COLUMN time_pull_back.assigned_to IS 'The named person who decides it (never the worker).';
COMMENT ON COLUMN time_pull_back.bp_instance_id IS 'The psa_time_pull_back process.';
COMMENT ON COLUMN time_pull_back.bp_task_id IS 'The one approval task in the shared inbox.';
COMMENT ON COLUMN time_pull_back.held_billable_id IS 'The billable row put on hold by the pull-back, if it was unbilled.';
COMMENT ON COLUMN time_pull_back.outcome IS 'open, confirmed (the person approved the time: the hold is released) or returned (the row stays on hold).';
COMMENT ON COLUMN time_pull_back.decided_by IS 'Who decided the task.';
COMMENT ON COLUMN time_pull_back.decided_at IS 'When.';
COMMENT ON COLUMN time_pull_back.decision_comment IS 'Their comment.';
COMMENT ON COLUMN time_pull_back.created_at IS 'When it was pulled back.';
ALTER TABLE time_pull_back ENABLE ROW LEVEL SECURITY;
ALTER TABLE time_pull_back FORCE ROW LEVEL SECURITY;
REVOKE ALL ON time_pull_back FROM core_app;
CREATE FUNCTION time_pull_back_fixed() RETURNS trigger LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
  IF TG_OP = 'DELETE' OR (OLD.time_entry_id, OLD.pulled_by, OLD.reason, OLD.assigned_to, OLD.bp_task_id, OLD.created_at)
       IS DISTINCT FROM (NEW.time_entry_id, NEW.pulled_by, NEW.reason, NEW.assigned_to, NEW.bp_task_id, NEW.created_at)
     OR OLD.outcome <> 'open' THEN
    RAISE EXCEPTION 'time_pull_back: who pulled it back and why never change, and a decided pull-back is final' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_time_pull_back_fixed BEFORE UPDATE OR DELETE ON time_pull_back FOR EACH ROW EXECUTE FUNCTION time_pull_back_fixed();

INSERT INTO bp_definition (bp_type, version, active, input_schema, steps) VALUES
  ('psa_time_pull_back', 1, true,
   '{"type":"object","required":["time_entry_id","reason"],"properties":{"time_entry_id":{"type":"string","format":"uuid"},"reason":{"type":"string"}}}',
   '[{"key":"decide","type":"approval","role":"project_manager"}]')
ON CONFLICT DO NOTHING;

-- Who may decide a pulled-back entry: someone with standing on this time. The entry's approver, the project manager,
-- a person in the worker's manager chain, or a holder of project_manager whose scope covers the project. Nobody else
-- sees the worker's hours in their inbox or can release the billable hold.
CREATE FUNCTION pull_back_decider_ok(p_entry uuid, p_person uuid) RETURNS boolean
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  WITH e AS (SELECT te.employment_id, p.id AS project_id, p.manager_person_id, p.org_unit_id, a.exception_person_id
               FROM time_entry te JOIN project p ON p.id = te.project_id
               LEFT JOIN time_approval a ON a.time_entry_id = te.id
              WHERE te.id = p_entry),
  chain AS (
    WITH RECURSIVE c AS (
      SELECT m.employment_id, m.person_id, 1 AS depth FROM e, LATERAL org_manager_of(e.employment_id) m
      UNION ALL
      SELECT m.employment_id, m.person_id, c.depth + 1 FROM c, LATERAL org_manager_of(c.employment_id) m
       WHERE c.depth < 25 AND m.employment_id IS DISTINCT FROM c.employment_id)
    SELECT person_id FROM c),
  held AS (
    SELECT a.position_id, ps.supervisory_org_id
      FROM employment em
      JOIN assignment a ON a.employment_id = em.id AND a.valid_during @> current_date AND upper_inf(a.recorded_during)
      JOIN position ps ON ps.id = a.position_id
     WHERE em.person_id = p_person AND em.status IN ('active', 'on_leave'))
  SELECT p_person IS NOT NULL AND EXISTS (SELECT 1 FROM e) AND (
       EXISTS (SELECT 1 FROM e WHERE p_person IN (e.exception_person_id, e.manager_person_id))
    OR EXISTS (SELECT 1 FROM chain WHERE chain.person_id = p_person)
    OR EXISTS (SELECT 1 FROM e, held h JOIN role_assignment ra ON ra.position_id = h.position_id
                WHERE ra.role_code = 'project_manager' AND ra.valid_during @> current_date AND (
                      ra.scope = 'all'
                   OR (ra.scope = 'org' AND coalesce(ra.org_unit_id, h.supervisory_org_id) = e.org_unit_id)
                   OR (ra.scope = 'org_subtree' AND EXISTS (SELECT 1 FROM org_closure oc
                         WHERE oc.ancestor_id = coalesce(ra.org_unit_id, h.supervisory_org_id) AND oc.descendant_id = e.org_unit_id)))))
$$;
REVOKE EXECUTE ON FUNCTION pull_back_decider_ok(uuid, uuid) FROM PUBLIC;
COMMENT ON FUNCTION pull_back_decider_ok(uuid, uuid) IS 'PSA-019: may this person decide a pull-back of this time entry (approver, project manager, worker''s manager chain, or project_manager role covering the project)?';

-- Pull an entry the rule approved back for a person to decide.
CREATE FUNCTION pull_back_time(p_entry uuid, p_reason text, p_to uuid DEFAULT NULL) RETURNS uuid
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); a time_approval; e time_entry; pj project; worker uuid; who uuid; b billable_transaction;
        inst uuid; tk uuid; held uuid; ev bigint; pid uuid;
BEGIN
  IF me IS NULL OR core_via_agent() IS NOT NULL THEN
    RAISE EXCEPTION 'pull_back_time: a signed-in person pulls time back, not an agent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_reason IS NULL OR length(btrim(p_reason)) < 3 THEN
    RAISE EXCEPTION 'pull_back_time: give a reason' USING ERRCODE = '22023';
  END IF;
  SELECT * INTO e FROM time_entry WHERE id = p_entry FOR UPDATE;
  SELECT * INTO a FROM time_approval WHERE time_entry_id = p_entry;
  SELECT * INTO pj FROM project WHERE id = e.project_id;
  IF e.id IS NULL OR a.time_entry_id IS NULL OR NOT (a.exception_person_id = me OR pj.manager_person_id = me) THEN
    RAISE EXCEPTION 'pull_back_time: no entry % whose approval is yours to review', p_entry USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF a.outcome <> 'rule_approved' THEN
    RAISE EXCEPTION 'pull_back_time: entry % was not approved by rule (it is %)', p_entry, a.outcome USING ERRCODE = '22023';
  END IF;
  IF EXISTS (SELECT 1 FROM time_pull_back WHERE time_entry_id = p_entry) THEN
    RAISE EXCEPTION 'pull_back_time: entry % is already pulled back', p_entry USING ERRCODE = '22023';
  END IF;
  SELECT bt.* INTO b FROM billable_transaction bt JOIN project_transaction t ON t.id = bt.project_transaction_id
   WHERE t.source_type = 'time' AND t.source_id = p_entry FOR UPDATE OF bt;
  IF e.status = 'billed' OR b.status = 'invoiced' THEN
    RAISE EXCEPTION 'pull_back_time: entry % is already invoiced, so it cannot be pulled back; correct it on a credit note', p_entry
      USING ERRCODE = '22023';
  END IF;
  IF b.id IS NOT NULL AND EXISTS (SELECT 1 FROM invoice_line_source s WHERE s.billable_transaction_id = b.id AND s.released_at IS NULL) THEN
    RAISE EXCEPTION 'pull_back_time: entry % is on a draft invoice; discard the draft first', p_entry USING ERRCODE = '22023';
  END IF;
  SELECT person_id INTO worker FROM employment WHERE id = e.employment_id;
  -- Who decides: the named person, else the entry's approver, else the worker's manager; never the worker, and never
  -- the person pulling it back (the inbox does not let anyone decide what they raised).
  who := p_to;
  IF who IS NULL AND a.exception_person_id <> me THEN
    who := a.exception_person_id;
  END IF;
  IF who IS NULL THEN
    BEGIN
      SELECT r.assignee_person_id INTO who FROM resolve_approver('manager', e.employment_id, me) r LIMIT 1;
    EXCEPTION WHEN OTHERS THEN
      who := NULL;
    END;
    IF who IN (me, worker) THEN who := NULL; END IF;
  END IF;
  IF who IS NULL OR who IN (me, worker) OR NOT EXISTS (SELECT 1 FROM person WHERE id = who) THEN
    RAISE EXCEPTION 'pull_back_time: name the person who decides it (not the worker and not yourself)' USING ERRCODE = '22023';
  END IF;
  IF NOT pull_back_decider_ok(p_entry, who) THEN
    RAISE EXCEPTION 'pull_back_time: % has no standing on this time; name its approver, the project manager, someone in the worker''s manager chain or a project manager for the project', who
      USING ERRCODE = 'insufficient_privilege';
  END IF;

  INSERT INTO bp_instance (bp_type, bp_version, subject_type, subject_id, input, status, effective_date, initiator_person_id)
  VALUES ('psa_time_pull_back', 1, 'time_entry', p_entry,
          jsonb_build_object('time_entry_id', p_entry, 'rule_id', a.rule_id, 'rule_version', a.rule_version,
                             'pulled_by', me, 'reason', p_reason), 'in_progress', current_date, me)
  RETURNING id INTO inst;
  INSERT INTO bp_task (bp_instance_id, step_key, step_type, assignee_person_id, status, summary, comment, owning_role, waiting_on)
  VALUES (inst, 'decide', 'approval', who, 'open',
          format('Decide time approved by rule %s: %s hours on %s, %s (pulled back by %s)', a.rule_id, e.hours,
                 coalesce(pj.code, 'no project'), e.work_date, (SELECT preferred_name FROM person WHERE id = me)),
          p_reason, 'project_manager', 'approver')
  RETURNING id INTO tk;
  -- Hold the money while a person looks at it.
  IF b.status = 'unbilled' THEN
    ev := core_insert_event('billable_item.held', 'billable_transaction', b.id, current_date,
      jsonb_build_object('project_id', b.project_id, 'from_status', b.status, 'to_status', 'on_hold', 'amount', b.amount,
                         'currency', b.currency, 'txn_date', b.txn_date),
      jsonb_build_object('status', b.status), NULL, 'Pulled back for review: ' || p_reason, NULL, NULL, NULL, NULL);
    UPDATE billable_transaction SET status = 'on_hold', updated_at = now() WHERE id = b.id;
    INSERT INTO billable_action (billable_transaction_id, action, from_status, to_status, reason, amount, decided_by, event_id)
    VALUES (b.id, 'hold', b.status, 'on_hold', 'Pulled back for review: ' || p_reason, b.amount, me, ev);
    held := b.id;
  END IF;
  INSERT INTO time_pull_back (time_entry_id, pulled_by, reason, assigned_to, bp_instance_id, bp_task_id, held_billable_id)
  VALUES (p_entry, me, p_reason, who, inst, tk, held) RETURNING id INTO pid;
  PERFORM core_insert_event('time_approval.pulled_back', 'time_entry', p_entry, current_date,
    jsonb_build_object('rule_id', a.rule_id, 'rule_version', a.rule_version, 'assigned_to', who, 'bp_task_id', tk,
                       'billable_held', held IS NOT NULL),
    NULL, NULL, p_reason, inst, NULL, NULL, NULL);
  RETURN tk;
END $$;

-- The person's decision on a pull-back task (called by the core decision hook).
CREATE FUNCTION time_pull_back_decided(p_task uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE tk bp_task; pb time_pull_back; worker uuid; decider uuid; b billable_transaction; ev bigint;
BEGIN
  SELECT * INTO tk FROM bp_task WHERE id = p_task;
  SELECT * INTO pb FROM time_pull_back WHERE bp_task_id = p_task FOR UPDATE;
  IF NOT FOUND OR pb.outcome <> 'open' THEN
    RETURN;
  END IF;
  decider := coalesce(tk.decided_by, core_person_id());
  SELECT em.person_id INTO worker FROM time_entry e JOIN employment em ON em.id = e.employment_id WHERE e.id = pb.time_entry_id;
  IF worker IN (decider, tk.on_behalf_of_person_id) THEN
    RAISE EXCEPTION 'time pull-back: nobody decides their own time' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF pb.pulled_by IN (decider, tk.on_behalf_of_person_id) THEN
    RAISE EXCEPTION 'time pull-back: the person who pulled it back does not decide it' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF tk.status NOT IN ('approved', 'denied', 'sent_back') THEN
    RETURN;
  END IF;
  UPDATE time_pull_back SET outcome = CASE WHEN tk.status = 'approved' THEN 'confirmed' ELSE 'returned' END,
         decided_by = decider, decided_at = coalesce(tk.decided_at, now()), decision_comment = tk.comment
   WHERE id = pb.id;
  IF tk.status = 'approved' AND pb.held_billable_id IS NOT NULL THEN
    SELECT * INTO b FROM billable_transaction WHERE id = pb.held_billable_id FOR UPDATE;
    -- Release only this pull-back's own hold: if anyone has acted on the row since, leave it to them.
    IF b.status = 'on_hold' AND b.rate IS NOT NULL AND (
         SELECT ba.action = 'hold' AND ba.decided_by = pb.pulled_by AND ba.reason = 'Pulled back for review: ' || pb.reason
           FROM billable_action ba WHERE ba.billable_transaction_id = b.id ORDER BY ba.created_at DESC, ba.id DESC LIMIT 1) THEN
      ev := core_insert_event('billable_item.released', 'billable_transaction', b.id, current_date,
        jsonb_build_object('project_id', b.project_id, 'from_status', b.status, 'to_status', 'unbilled', 'amount', b.amount,
                           'currency', b.currency, 'txn_date', b.txn_date),
        jsonb_build_object('status', b.status), NULL, 'Confirmed after pull-back', NULL, NULL, NULL, NULL);
      UPDATE billable_transaction SET status = 'unbilled', updated_at = now() WHERE id = b.id;
      INSERT INTO billable_action (billable_transaction_id, action, from_status, to_status, reason, amount, decided_by, event_id)
      VALUES (b.id, 'release', 'on_hold', 'unbilled', 'Confirmed after pull-back', b.amount, decider, ev);
    END IF;
  END IF;
  UPDATE bp_instance SET status = 'completed' WHERE id = pb.bp_instance_id;
END $$;
REVOKE EXECUTE ON FUNCTION time_pull_back_decided(uuid) FROM PUBLIC;
INSERT INTO bp_decision_hook (bp_type, step_key, handler, purpose)
VALUES ('psa_time_pull_back', 'decide', 'time_pull_back_decided(uuid)',
        'PSA-019: settle a pulled-back time entry: approved releases its billable hold, returned keeps it held')
ON CONFLICT (bp_type, step_key) DO UPDATE SET handler = EXCLUDED.handler, purpose = EXCLUDED.purpose;

-- ---------------------------------------------------------------------------------------------------------------
-- The digest. Entries the rule approved for an approver, by the ISO week of their work date.
CREATE FUNCTION time_rule_digest(p_week date, p_approver uuid DEFAULT NULL) RETURNS jsonb
  LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE me uuid := core_person_id(); who uuid := coalesce(p_approver, me); wk date := date_trunc('week', p_week)::date;
        rules jsonb;
BEGIN
  IF who IS NULL OR (who IS DISTINCT FROM me AND NOT (me IS NULL AND inbox_owner_session())) THEN
    RAISE EXCEPTION 'time_rule_digest: your own digest only (the weekly run reads everyone''s as the owner)'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  WITH done AS (
    SELECT a.time_entry_id AS id, a.rule_id, a.rule_version, a.amount_limit, coalesce(a.billable_value, 0) AS value,
           e.hours, e.work_date, pr.code AS project, p.preferred_name AS worker, k.facts,
           EXISTS (SELECT 1 FROM time_pull_back x WHERE x.time_entry_id = a.time_entry_id) AS pulled_back
      FROM time_approval a JOIN time_entry e ON e.id = a.time_entry_id
      LEFT JOIN project pr ON pr.id = e.project_id
      JOIN employment em ON em.id = e.employment_id JOIN person p ON p.id = em.person_id
      CROSS JOIN LATERAL time_entry_checks(e.id) k
     WHERE a.outcome = 'rule_approved' AND a.exception_person_id = who
       AND e.work_date BETWEEN wk AND wk + 6),
  near AS (
    -- One row per entry and numeric threshold: how far below the threshold it was.
    SELECT d.*, t.threshold, t.label, t.observed, t.limit_value, t.limit_value - t.observed AS margin
      FROM done d CROSS JOIN LATERAL (VALUES
        ('amount_limit', 'Billable value against the amount limit', d.value, d.amount_limit),
        ('daily_hours', 'Hours that day against the daily limit', (d.facts ->> 'hours_day')::numeric, (d.facts ->> 'limit')::numeric),
        ('planned_hours', 'Hours that week against the planned hours', (d.facts ->> 'hours_week')::numeric, (d.facts ->> 'planned')::numeric)
      ) AS t(threshold, label, observed, limit_value)
     WHERE t.limit_value IS NOT NULL AND t.observed IS NOT NULL),
  ranked AS (
    SELECT n.*, row_number() OVER (PARTITION BY n.rule_id, n.rule_version, n.threshold
                                   ORDER BY n.margin, n.work_date, n.id) AS rk
      FROM near n),
  per_threshold AS (
    SELECT rule_id, rule_version, threshold, min(label) AS label,
           jsonb_agg(jsonb_build_object('time_entry_id', id, 'worker', worker, 'project', project, 'date', work_date,
                                        'hours', hours, 'observed', observed, 'limit', limit_value, 'margin', margin,
                                        'pulled_back', pulled_back) ORDER BY rk) AS nearest
      FROM ranked WHERE rk <= 3 GROUP BY rule_id, rule_version, threshold),
  per_rule AS (
    SELECT rule_id, rule_version, count(*) AS entries, sum(hours) AS hours, sum(value) AS amount,
           count(*) FILTER (WHERE pulled_back) AS pulled_back
      FROM done GROUP BY rule_id, rule_version)
  SELECT coalesce(jsonb_agg(jsonb_build_object(
           'rule_id', r.rule_id, 'rule_version', r.rule_version, 'entries', r.entries, 'hours', r.hours,
           'amount', r.amount, 'pulled_back', r.pulled_back,
           'thresholds', coalesce((SELECT jsonb_agg(jsonb_build_object('threshold', t.threshold, 'label', t.label, 'nearest', t.nearest)
                                                    ORDER BY array_position(ARRAY['amount_limit', 'daily_hours', 'planned_hours'], t.threshold))
                                    FROM per_threshold t WHERE t.rule_id = r.rule_id AND t.rule_version = r.rule_version), '[]'))
           ORDER BY r.rule_id, r.rule_version), '[]')
    INTO rules FROM per_rule r;
  RETURN jsonb_build_object(
    'week', wk, 'approver', jsonb_build_object('id', who, 'name', (SELECT preferred_name FROM person WHERE id = who)),
    'kill_switch', time_rule_switch_state(),
    'rules', rules,
    'entries', coalesce((SELECT sum((x ->> 'entries')::int) FROM jsonb_array_elements(rules) x), 0),
    'action', 'Pull back any entry with pull_back_time(entry, reason): a named person then decides it in the inbox. Nothing here needs clearing.');
END $$;

-- Everyone with rule-approved time in a week: whom the weekly run sends a digest to.
CREATE FUNCTION time_rule_digest_recipients(p_week date) RETURNS TABLE (approver_person_id uuid, entries bigint)
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
  SELECT a.exception_person_id, count(*) FROM time_approval a JOIN time_entry e ON e.id = a.time_entry_id
   WHERE a.outcome = 'rule_approved' AND inbox_owner_session() AND core_person_id() IS NULL
     AND e.work_date BETWEEN date_trunc('week', p_week)::date AND date_trunc('week', p_week)::date + 6
   GROUP BY a.exception_person_id ORDER BY 1
$$;

REVOKE ALL ON FUNCTION time_rule_switch_state(), pull_back_time(uuid, text, uuid), time_rule_digest(date, uuid),
  time_rule_digest_recipients(date), time_pull_back_fixed() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION time_rule_switch_state(), pull_back_time(uuid, text, uuid), time_rule_digest(date, uuid) TO core_app;
