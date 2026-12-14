-- HR-010 slice 2, migration 0078: the payslips the payroll provider returns, kept for each employee.
--
-- Before: 0074 sends the period's file and locks a record of it. What came back, the payslip of each employee, had
-- nowhere to go: the core holds no document about a person.
--
-- After:
-- * payslip holds one document per locked export version and employment: the PDF itself (bytea; a blueprint that
--   must run free of charge keeps it in the database), its sha256 and size, the pay period, who imported it and when.
--   Class compensation. It is the first document table of the core and holds payslips only; a general document area
--   (other kinds, other classes) is not built here.
-- * Who reads it: the employee whose payslip it is, and a payroll administrator who may run the export (payroll_admin
--   over everyone, payroll_export_may of 0074). Nobody else: not the manager and not an HR partner, although both
--   read pay (0009), and no agent session at all, not even one acting for the owner or for payroll (SEC-002). The
--   read policy has the SEC-008 shape of 0053, so a payroll administrator's read of someone's payslip is logged and
--   the employee sees it in me_read_log; reading one's own is not logged, as for every own record (0053).
-- * payslip_import(company, month, version, documents, dry run) is the only way in. It previews by default. A payroll
--   administrator applies it as a person; an agent may preview and is refused the apply (human_only). Every document
--   names an employee number that the locked version sent a record for, so a payslip can only be attached to an
--   employment the export covered. All or nothing: one refused document and nothing is stored. Importing the same
--   bytes again for the same version and employee stores nothing (idempotent); other bytes are refused until the
--   held payslip is withdrawn.
-- * A payslip is kept as written. payslip_withdraw removes one that was attached wrongly (the reason is a code, never
--   free text), and erasure removes them with the person.
-- * Erasure and retention (SEC-011): core_erase_scope and core_erase are wrapped, not copied (as HR-013 does for
--   applications), so whatever they are when this migration runs still runs inside. The scope counts the person's
--   payslips and holds the erasure while one is inside its retention period: core_retention_payslip_years (6) from
--   the end of the UK tax year (5 April) its pay period ends in, the payslip row of security/privacy/retention.csv.
--   The erase deletes them. The subject export (0068) finds the table by its foreign keys.
-- * The subject export lists a document, it does not carry it. 0068 put every column of an "about" row into the one
--   jsonb document, and a bytea column goes into jsonb as hex text, twice its size: a person's payslips (up to 5 MB
--   each, one a month for years) would pass the 255 MB a jsonb value can hold and the export would fail for exactly
--   the people with the longest record. core_subject_store_rows now gives any bytea column as its length and its
--   SHA-256 ({"bytes": n, "sha256": hex}), for every store, the officer's export and my_data() alike. A payslip row
--   in the export so names the document (file_name, bytes, content_sha256) without holding it; the person opens
--   their own from payslip, and the officer hands over the files by that list.
--
-- Events: payslip.imported (one per import, with the count) and payslip.withdrawn (with the reason code), both about
-- the company. Neither names an employee, so an erasure has nothing to shred in them.
--
-- Not in this slice: bank details in the export file (see blueprint/core/design.md, HR-010).

-- ---------------------------------------------------------------------------------------------------------------
create table payslip (
  id bigint generated always as identity primary key,
  person_id uuid not null references person,
  employment_id uuid not null references employment,
  export_version_id bigint not null references payroll_export_version,
  period daterange not null,
  file_name text not null check (length(file_name) between 1 and 200 and file_name !~ '[/\\[:cntrl:]]'),
  media_type text not null check (media_type = 'application/pdf'),
  content bytea not null check (length(content) between 1 and 5242880),
  content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
  bytes int not null check (bytes > 0),
  imported_by uuid not null references person,
  imported_at timestamptz not null default now(),
  event_id bigint references event_log,
  unique (export_version_id, employment_id),
  check (bytes = length(content)));
create index payslip_person on payslip (person_id);
create index payslip_employment on payslip (employment_id);
comment on table payslip is 'HR-010: the payslip the payroll provider returned for one employment and one locked payroll export version, kept for the employee (owner: payroll). Read by the employee whose it is and by a payroll administrator over everyone (logged, SEC-008); never by a manager, an HR partner or an agent session. Written only by payslip_import; kept as written until payslip_withdraw or the person''s erasure removes it. Sensitivity class: compensation.';
comment on column payslip.id is 'Row id.';
comment on column payslip.person_id is 'The employee whose payslip it is (person.id).';
comment on column payslip.employment_id is 'The employment it was paid under.';
comment on column payslip.export_version_id is 'The locked payroll export version it answers (payroll_export_version.id): the version that sent this employment''s record.';
comment on column payslip.period is 'The pay period, as payroll_export.period.';
comment on column payslip.file_name is 'The document''s file name as imported: no path, at most 200 characters.';
comment on column payslip.media_type is 'application/pdf, the only kind taken.';
comment on column payslip.content is 'The document itself, at most 5 MB. Pay data.';
comment on column payslip.content_sha256 is 'sha256 of the content, lower-case hex: how an import tells the same document from another.';
comment on column payslip.bytes is 'Size of the content in bytes.';
comment on column payslip.imported_by is 'The payroll administrator who imported it (person.id). Never an agent.';
comment on column payslip.imported_at is 'When it was imported.';
comment on column payslip.event_id is 'The payslip.imported event of the import that stored it.';
insert into sensitivity_register (table_name, class, person_column) values ('payslip', 'compensation', 'person_id');

alter table payslip enable row level security;
alter table payslip force row level security;
revoke all on payslip from public;
grant select on payslip to core_app;
-- The read policy asks this as the reader. payroll_export_may itself stays ungranted (0074).
create function payslip_payroll_reader() returns boolean language sql stable security definer as $$ select payroll_export_may() $$;
comment on function payslip_payroll_reader() is 'HR-010: true for a signed-in payroll administrator who may run the payroll export (payroll_export_may): the one reader of a payslip besides its owner. Asked by the read policy of payslip.';
-- The SEC-008 shape (0053, checked by the SEC-014 gate of 0061): one WHEN, the logger called once. The reader is the
-- owner or a payroll administrator over everyone, and never an agent session. core_note_read logs nothing for one's
-- own record and refuses a caller without the compensation grant over the person.
create policy payslip_read on payslip for select to core_app
  using (case when (select core_via_agent()) is null
                   and (person_id = (select core_person_id()) or (select payslip_payroll_reader()))
              then core_log.core_note_read(person_id, 'compensation'::text) else false end);

-- Kept as written: no update, no truncate, and a delete only from payslip_withdraw (that one row) or from the
-- erasure of the person (their rows). Security invoker: nothing here needs the owner's rights.
create function payslip_kept() returns trigger language plpgsql security invoker as $$
begin
  if tg_op = 'DELETE' and coalesce(current_setting('payslip.removing', true), '') in ('payslip:' || old.id, 'person:' || old.person_id) then
    return old;
  end if;
  raise exception 'payslip: a payslip is kept as written; payslip_withdraw removes one attached wrongly'
    using errcode = 'insufficient_privilege';
end $$;
comment on function payslip_kept() is 'HR-010: refuses any update or truncate of a payslip, and any delete but the ones payslip_withdraw and the person''s erasure make.';
create trigger payslip_kept before update or delete on payslip for each row execute function payslip_kept();
create trigger payslip_no_truncate before truncate on payslip for each statement execute function payslip_kept();

-- The export version a company, month and version number name, with its period. Internal.
create function payslip_version(p_company uuid, p_month date, p_version int, out version_id bigint, out export_id bigint,
                                out period daterange)
language sql stable security definer as $$
  select v.id, e.id, e.period
  from payroll_export e join payroll_export_version v on v.export_id = e.id
  where e.company_id = p_company and v.version = p_version
    and e.period = (select daterange(d.p_from, d.p_to + 1) from payroll_export_period(p_month) d)
$$;
comment on function payslip_version(uuid, date, integer) is 'HR-010: the locked payroll export version of a company for the month holding p_month, by version number, with the export and its period. Internal to payslip_import.';

-- Import the payslips of one locked version. p_documents: [{employee_number, file_name, media_type, content_base64}].
create function payslip_import(p_company uuid, p_month date, p_version int, p_documents jsonb, p_dry_run boolean default true)
returns jsonb language plpgsql volatile security definer as $$
declare
  me uuid := core_person_id(); v record; d jsonb; ord int := 0; out_docs jsonb := '[]'; seen text[] := '{}';
  num text; fname text; body bytea; sha text; problem text; status text; emp employment; held payslip;
  n_new int := 0; n_same int := 0; n_bad int := 0; ev bigint; missing jsonb;
begin
  if p_company is null or p_month is null or not payroll_export_may()
     or not exists (select 1 from org_unit where id = p_company and org_type = 'company') then
    raise exception 'payslip_import: no company % whose payroll you may export', p_company using errcode = 'insufficient_privilege';
  end if;
  if not coalesce(p_dry_run, true) and core_via_agent() is not null then
    raise exception 'payslip_import: payslips are imported by the person, not by an agent (human_only, SEC-002); an agent may preview'
      using errcode = 'insufficient_privilege';
  end if;
  select * into v from payslip_version(p_company, p_month, p_version);
  if v.version_id is null then
    raise exception 'payslip_import: this company has no locked payroll export version % for that month', p_version
      using errcode = 'invalid_parameter_value';
  end if;
  if p_documents is null or jsonb_typeof(p_documents) <> 'array' or jsonb_array_length(p_documents) not between 1 and 500 then
    raise exception 'payslip_import: give 1 to 500 documents as [{employee_number, file_name, media_type, content_base64}]'
      using errcode = 'invalid_parameter_value';
  end if;
  -- Two imports of one version wait for each other, so the same document is never stored twice.
  perform pg_advisory_xact_lock(hashtext('payslip_import:' || v.version_id));

  for d in select x from jsonb_array_elements(p_documents) with ordinality t (x, o) order by o loop
    ord := ord + 1; problem := null; status := null; body := null; sha := null; emp := null; held := null;
    num := d ->> 'employee_number'; fname := d ->> 'file_name';
    if jsonb_typeof(d) <> 'object' or num is null then
      problem := 'no employee_number';
    elsif num = any (seen) then
      problem := 'named twice in this import';
    else
      seen := seen || num;
      -- Only an employment this version sent a record for. worker_number is unique per person's employment here
      -- because the join goes through the version's own lines.
      select e.* into emp from payroll_export_line l join employment e on e.id = l.employment_id
       where l.version_id = v.version_id and l.change <> 'removed' and e.worker_number = num;
      if emp.id is null then
        problem := 'this export version sent no record for that employee number';
      elsif exists (select 1 from erasure_register r where r.kind = 'person' and r.subject_id = emp.person_id) then
        problem := 'the person was erased; nothing more is kept about them';
      elsif fname is null or length(fname) not between 1 and 200 or fname ~ '[/\\[:cntrl:]]' then
        problem := 'file_name must be 1 to 200 characters with no path';
      elsif d ->> 'media_type' is distinct from 'application/pdf' then
        problem := 'media_type must be application/pdf';
      else
        begin
          body := decode(d ->> 'content_base64', 'base64');
        exception when others then
          body := null;
        end;
        if body is null or length(body) = 0 then
          problem := 'content_base64 is not base64 content';
        elsif length(body) > 5242880 then
          problem := 'the document is larger than 5 MB';
        elsif substring(body from 1 for 5) <> convert_to('%PDF-', 'UTF8') then
          problem := 'the content is not a PDF';
        else
          sha := encode(sha256(body), 'hex');
          select * into held from payslip p where p.export_version_id = v.version_id and p.employment_id = emp.id;
          if held.id is null then
            status := 'new';
          elsif held.content_sha256 = sha then
            status := 'unchanged';
          else
            problem := 'another payslip is held for this employee and version; withdraw it first (payslip_withdraw)';
          end if;
        end if;
      end if;
    end if;
    if problem is not null then
      status := 'refused'; n_bad := n_bad + 1;
    elsif status = 'new' then
      n_new := n_new + 1;
    else
      n_same := n_same + 1;
    end if;
    out_docs := out_docs || (jsonb_build_object('employee_number', num, 'status', status, 'bytes', length(body))
                             || case when problem is null then '{}'::jsonb else jsonb_build_object('problem', problem) end
                             || jsonb_build_object('_employment_id', emp.id, '_person_id', emp.person_id, '_n', ord, '_sha', sha));
  end loop;

  if not coalesce(p_dry_run, true) then
    if n_bad > 0 then
      raise exception 'payslip_import: nothing was imported; % document(s) refused: %', n_bad,
        (select string_agg((x ->> 'employee_number') || ': ' || (x ->> 'problem'), '; ') from jsonb_array_elements(out_docs) x
          where x ->> 'status' = 'refused') using errcode = 'invalid_parameter_value';
    end if;
    if n_new > 0 then
      ev := core_append_event_owner('payslip.imported', 'org_unit', p_company, upper(v.period) - 1,
              jsonb_build_object('export_id', v.export_id, 'version', p_version, 'period_start', to_char(lower(v.period), 'YYYY-MM-DD'),
                                 'period_end', to_char(upper(v.period) - 1, 'YYYY-MM-DD'), 'imported', n_new, 'unchanged', n_same));
      insert into payslip (person_id, employment_id, export_version_id, period, file_name, media_type, content, content_sha256,
                           bytes, imported_by, event_id)
      select (x ->> '_person_id')::uuid, (x ->> '_employment_id')::uuid, v.version_id, v.period, src ->> 'file_name', 'application/pdf',
             decode(src ->> 'content_base64', 'base64'), x ->> '_sha', (x ->> 'bytes')::int, me, ev
      from jsonb_array_elements(out_docs) x
      join jsonb_array_elements(p_documents) with ordinality s (src, o) on o = (x ->> '_n')::int
      where x ->> 'status' = 'new';
      -- The administrator handled these people's pay documents: each is a logged access to their pay (SEC-008).
      perform core_log.core_note_read((x ->> '_person_id')::uuid, 'compensation')
      from jsonb_array_elements(out_docs) x where x ->> 'status' = 'new';
    end if;
  end if;

  -- Employees this version sent a record for who have no payslip (after this import, when it is applied).
  select coalesce(jsonb_agg(e.worker_number order by e.worker_number collate "C"), '[]') into missing
  from payroll_export_line l join employment e on e.id = l.employment_id
  where l.version_id = v.version_id and l.change <> 'removed'
    and not exists (select 1 from payslip p where p.export_version_id = v.version_id and p.employment_id = l.employment_id)
    and not exists (select 1 from jsonb_array_elements(out_docs) x
                     where x ->> '_employment_id' = l.employment_id::text and x ->> 'status' = 'new');
  return jsonb_build_object(
    'export', jsonb_build_object('company_id', p_company, 'period_start', to_char(lower(v.period), 'YYYY-MM-DD'),
                                 'period_end', to_char(upper(v.period) - 1, 'YYYY-MM-DD'), 'version', p_version),
    'dry_run', coalesce(p_dry_run, true), 'applied', not coalesce(p_dry_run, true),
    'counts', jsonb_build_object('new', n_new, 'unchanged', n_same, 'refused', n_bad),
    'documents', (select coalesce(jsonb_agg(x - '_employment_id' - '_person_id' - '_n' - '_sha' order by o), '[]')
                  from jsonb_array_elements(out_docs) with ordinality t (x, o)),
    'without_payslip', missing, 'event_id', ev);
end $$;
comment on function payslip_import(uuid, date, integer, jsonb, boolean) is 'HR-010: import the payslips the provider returned for one locked payroll export version of a company (the month holding p_month, the version number), as [{employee_number, file_name, media_type, content_base64}]; PDF only, 5 MB each, 500 a call. Previews by default: each document''s status (new, unchanged, refused with the problem) and the employees still without a payslip. Applied (p_dry_run false) by a payroll administrator over everyone, as a person, never an agent; all or nothing. The same document again stores nothing; a different one is refused until the held payslip is withdrawn. Writes payslip.imported and logs the access to each person''s pay.';

-- Remove a payslip that was attached wrongly. The reason is a code, so nothing here can name a person.
create function payslip_withdraw(p_payslip bigint, p_reason text) returns jsonb
language plpgsql volatile security definer as $$
declare p payslip; ex record; ev bigint;
begin
  if not payroll_export_may() then
    raise exception 'payslip_withdraw: no payslip % you may withdraw', p_payslip using errcode = 'insufficient_privilege';
  end if;
  if core_via_agent() is not null then
    raise exception 'payslip_withdraw: a payslip is withdrawn by the person, not by an agent (human_only, SEC-002)'
      using errcode = 'insufficient_privilege';
  end if;
  if p_reason is null or p_reason not in ('wrong_employee', 'wrong_document', 'reissued') then
    raise exception 'payslip_withdraw: the reason is wrong_employee, wrong_document or reissued' using errcode = 'invalid_parameter_value';
  end if;
  select * into p from payslip where id = p_payslip for update;
  if p.id is null then
    raise exception 'payslip_withdraw: no payslip % you may withdraw', p_payslip using errcode = 'insufficient_privilege';
  end if;
  select e.id as export_id, e.company_id, v.version into ex
  from payroll_export_version v join payroll_export e on e.id = v.export_id where v.id = p.export_version_id;
  perform core_log.core_note_read(p.person_id, 'compensation');
  ev := core_append_event_owner('payslip.withdrawn', 'org_unit', ex.company_id, upper(p.period) - 1,
          jsonb_build_object('export_id', ex.export_id, 'version', ex.version, 'reason', p_reason));
  perform set_config('payslip.removing', 'payslip:' || p.id, true);
  delete from payslip where id = p.id;
  perform set_config('payslip.removing', '', true);
  return jsonb_build_object('withdrawn', p.id, 'reason', p_reason, 'event_id', ev);
end $$;
comment on function payslip_withdraw(bigint, text) is 'HR-010: remove a payslip that was attached wrongly (reason wrong_employee, wrong_document or reissued), so the right one can be imported. A payroll administrator over everyone, as a person, never an agent. Deletes the document, writes payslip.withdrawn (which names no employee) and logs the access to the person''s pay.';

-- ---------------------------------------------------------------------------------------------------------------
-- Erasure and retention (SEC-011). The scope and the erase as they stand run unchanged inside these wrappers.
create function core_retention_payslip_years() returns int language sql immutable as $$ select 6 $$;
comment on function core_retention_payslip_years() is
  'SEC-011: years a payslip is kept after the end of the tax year its pay period ends in (security/privacy/retention.csv).';

create function payslip_tax_year_end(p_day date) returns date language sql immutable as $$
  select make_date(extract(year from p_day)::int + case when p_day > make_date(extract(year from p_day)::int, 4, 5) then 1 else 0 end, 4, 5)
$$;
comment on function payslip_tax_year_end(date) is 'HR-010: the last day (5 April) of the UK tax year a date falls in.';

alter function core_erase_scope(text, uuid) rename to core_erase_scope_before_payslips;
comment on function core_erase_scope_before_payslips(text, uuid) is
  'SEC-011: the erasure scope as it stood before this wrap. core_erase_scope calls it and adds a person''s payslips.';

create function core_erase_scope(p_kind text, p_id uuid, out holds jsonb, out counts jsonb, out people uuid[],
                                 out employments uuid[], out instances uuid[], out events bigint[], out sods bigint[],
                                 out subjects uuid[], out names text[])
language plpgsql stable security definer as $$
begin
  select b.holds, b.counts, b.people, b.employments, b.instances, b.events, b.sods, b.subjects, b.names
    into holds, counts, people, employments, instances, events, sods, subjects, names
  from core_erase_scope_before_payslips(p_kind, p_id) b;
  if p_kind <> 'person' then
    return;
  end if;
  if exists (select 1 from payslip p where p.person_id = p_id
               and payslip_tax_year_end(upper(p.period) - 1) > current_date - make_interval(years => core_retention_payslip_years())) then
    holds := holds || jsonb_build_object('hold', 'payslip_retention',
      'why', format('A payslip is kept %s years after the end of the tax year it was paid in (security/privacy/retention.csv).',
                    core_retention_payslip_years()));
  end if;
  counts := counts || jsonb_build_object('payslips', (select count(*) from payslip p where p.person_id = p_id));
end $$;
comment on function core_erase_scope(text, uuid) is
  'SEC-011: what an erasure of a person or a rejected candidate''s hire process would touch, and the holds that refuse it, with a person''s payslips added: they are counted, and one still inside its retention period holds the erasure (HR-010). Internal to core_erase_plan and core_erase.';

alter function core_erase(text, uuid, text, text) rename to core_erase_before_payslips;
revoke execute on function core_erase_before_payslips(text, uuid, text, text) from core_app;
comment on function core_erase_before_payslips(text, uuid, text, text) is
  'SEC-011: the erasure as it stood before this wrap. Called only by core_erase, which also deletes the person''s payslips.';

create function core_erase(p_kind text, p_id uuid, p_reason text, p_token text) returns jsonb
language plpgsql volatile security definer as $$
declare res jsonb;
begin
  res := core_erase_before_payslips(p_kind, p_id, p_reason, p_token);
  if p_kind = 'person' then
    perform set_config('payslip.removing', 'person:' || p_id, true);
    delete from payslip p where p.person_id = p_id;
    perform set_config('payslip.removing', '', true);
  end if;
  return res;
end $$;
comment on function core_erase(text, uuid, text, text) is
  'SEC-011: erases a person, or a rejected candidate''s hire process, after core_erase_plan: a privacy officer, as a person, never an agent, never their own record or one they acted in, with a reason that does not name them and the plan''s token; refused while any hold stands. Writes person.erased or candidate.erased with the counts and the erased log rows, and a row in erasure_register. A person''s payslips are deleted (HR-010).';

-- ---------------------------------------------------------------------------------------------------------------
-- The subject export lists documents, it does not carry them. 0068's row reader as it stands, with one change: a
-- bytea column is given as its length and SHA-256, not its bytes (which jsonb would hold as hex, twice the size, and
-- a person's payslips together could pass the 255 MB one jsonb value may hold). For every store, not just payslip:
-- any document column a later table adds is listed the same way.
create or replace function core_subject_store_rows(p_sch text, p_tbl text, p_col text, p_role text, p_via text, p_via_col text,
                                                   p_ref_cols text[], p_ids uuid[])
returns jsonb language plpgsql stable as $$
declare
  reg regclass := format('%I.%I', p_sch, p_tbl)::regclass;
  cond text; cols text; got jsonb;
begin
  cond := case when p_via is null then format('t.%I = any ($1)', p_col)
               else format('t.%I in (select v.%I from %I.%I v where v.%I = any ($1))', p_col, split_part(p_via, '.', 3),
                           split_part(p_via, '.', 1), split_part(p_via, '.', 2), p_via_col) end;
  if p_role = 'about' then
    select string_agg(
             case when 'bytea'::regtype in (a.atttypid, ty.typbasetype)
                  then format('case when t.%1$I is not null then jsonb_build_object(''bytes'', octet_length(t.%1$I), '
                              '''sha256'', encode(sha256(t.%1$I), ''hex'')) end as %1$I', a.attname)
                  else format('t.%I', a.attname) end, ', ' order by a.attnum)
      into cols
      from pg_attribute a join pg_type ty on ty.oid = a.atttypid
     where a.attrelid = reg and a.attnum > 0 and not a.attisdropped and has_column_privilege(reg, a.attnum, 'select');
    if cols is null then
      return '[]';
    end if;
    execute format('select coalesce(jsonb_agg(to_jsonb(q)), ''[]'') from (select %s from %s t where %s) q', cols, reg, cond)
      into got using p_ids;
  else
    cols := case when coalesce(cardinality(p_ref_cols), 0) = 0 then 'jsonb_build_object(''row'', row_number() over ())'
                 else 'jsonb_build_object(' || (select string_agg(format('%L, t.%I', k, k), ', ') from unnest(p_ref_cols) k) || ')' end;
    execute format('select coalesce(jsonb_agg(q.k), ''[]'') from (select %s as k from %s t where %s) q', cols, reg, cond)
      into got using p_ids;
  end if;
  return got;
end $$;
comment on function core_subject_store_rows(text, text, text, text, text, text, text[], uuid[]) is
  'SEC-011: the rows of one discovered store for a set of person or employment ids, with the caller''s rights (security invoker): rows in full for an about store, a row reference for a names store. A bytea column (a document, such as payslip.content) is given as {"bytes", "sha256"}, never its bytes: the export lists a document and does not carry it (HR-010). Used by the subject export and my_data.';

do $$ declare f text; begin
  foreach f in array array['payslip_kept()', 'payslip_payroll_reader()', 'payslip_version(uuid, date, integer)',
                           'payslip_import(uuid, date, integer, jsonb, boolean)', 'payslip_withdraw(bigint, text)',
                           'core_retention_payslip_years()', 'payslip_tax_year_end(date)',
                           'core_erase_scope(text, uuid)', 'core_erase(text, uuid, text, text)',
                           'core_subject_store_rows(text, text, text, text, text, text, text[], uuid[])'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
  end loop;
end $$;
grant execute on function payslip_payroll_reader(), payslip_import(uuid, date, integer, jsonb, boolean), payslip_withdraw(bigint, text),
  core_erase(text, uuid, text, text) to core_app;
