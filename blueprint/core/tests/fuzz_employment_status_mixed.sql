-- HR-022 test helper: random mixes of plain writes and process functions on fresh employments. After every step,
-- worker_current, worker_as_of and the employment row must agree, and no termination may hide in history when the
-- row is not terminated and has no termination date. Refusals (invalid_parameter_value) are allowed. Prints the failure count, then samples.
create temp table ff (msg text);
do $$
<<f>>
declare td date; n int; k int; op int; id uuid; pid uuid; st text; dt date; wc record; wa record; e record; ev bigint; m text; log text;
  sts text[] := array['pre_hire','active','on_leave','terminated'];
begin
  perform setseed(0.42);
  select person_id into pid from employment limit 1;
  for n in 1..400 loop
    id := md5('mix:' || n)::uuid; log := '';
    insert into employment (id, person_id, worker_number, worker_type, status, hire_date, is_primary)
    values (id, pid, 'M' || n, 'employee', sts[1 + floor(random()*3)::int], current_date + (floor(random()*5)::int - 2) * 20, false);
    for k in 1..6 loop
      op := floor(random()*6)::int; dt := current_date + (floor(random()*9)::int - 3) * 15;
      st := sts[1 + floor(random()*4)::int];
      td := case when random() < 0.3 then null else dt end;
      m := null;
      begin
        insert into event_log (event_type, subject_type, subject_id, effective_date, actor_service)
        values ('t', 'employment', id, current_date, 'fz') returning event_log.id into ev;
        case op
          when 0 then update employment set status = st where employment.id = f.id; log := log || format(' upd status=%s', st);
          when 1 then update employment set termination_date = td where employment.id = f.id; log := log || format(' upd term=%s', td);
          when 2 then perform employment_terminate(id, dt, ev); log := log || format(' terminate %s', dt);
          when 3 then perform employment_correct_termination(id, dt, ev); log := log || format(' correct %s', dt);
          when 4 then perform employment_rescind_termination(id, ev); log := log || ' rescind';
          else perform employment_status_set(id, case when st = 'terminated' then 'on_leave' else st end, dt, ev); log := log || format(' set %s %s', st, dt);
        end case;
        select status, termination_date into wc from worker_current w where w.id = f.id;
        select status, termination_date into wa from worker_as_of() w where w.employment_id = f.id;
        select status, termination_date into e from employment x where x.id = f.id;
        if (wc.status, wc.termination_date) is distinct from (wa.status, wa.termination_date)
           or (wc.status = 'terminated') <> (e.status = 'terminated')
           or (e.termination_date is null and e.status <> 'terminated' and exists (select 1 from employment_status s where s.employment_id = f.id
                and upper_inf(s.recorded_during) and s.status = 'terminated' and lower(s.valid_during) > current_date)) then
          m := format('%s%s: current %s as_of %s row %s', id, log, wc, wa, e);
        end if;
        raise exception 'ok' using errcode = 'P0001';
      exception when sqlstate 'P0001' then
          if m is not null then insert into ff values (m); exit; end if;
        when sqlstate '22023' then null;
        when others then insert into ff values (format('%s%s: %s', id, log, sqlerrm)); exit;
      end;
      -- The check above ran in a rolled-back subtransaction; now apply the same step for real.
      begin
        case op
          when 0 then update employment set status = st where employment.id = f.id;
          when 1 then update employment set termination_date = td where employment.id = f.id;
          when 2 then perform employment_terminate(id, dt, null);
          when 3 then perform employment_correct_termination(id, dt, null);
          when 4 then perform employment_rescind_termination(id, null);
          else perform employment_status_set(id, case when st = 'terminated' then 'on_leave' else st end, dt, null);
        end case;
      exception when others then null;
      end;
    end loop;
  end loop;
end f $$;
select count(*) from ff;
select msg from ff limit 6;
