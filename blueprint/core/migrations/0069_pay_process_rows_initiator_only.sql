-- 0069: the rows of a process that carries pay are read directly only by its initiator; everyone else reads them
-- through a function that checks the compensation grant and logs the read (HR-034).
--
-- bp_task (summary, diff, context, comment) and bp_instance (input) were readable by anyone involved in the process
-- (0009: core_bp_involved, the initiator or an assignee of any of its tasks). For a pay change, a one-time payment, a
-- pay correction, a merit cycle, and a hire or job change that sets pay, those columns hold the amounts, the grade
-- range and the HR-019 figures. 0066 hid them in inbox_my_tasks() from a caller who may not read the worker's pay,
-- and refused a pay review step that would go to someone without the grant. It left the tables: an assignee without
-- the compensation grant (the HR owner taking a manager step past the top of the tree, a manager one level up, the
-- person a leaver's task was reassigned to) could select the same figures straight from bp_task and bp_instance, and
-- nothing was logged.
--
-- The row offered two ways out. Routing the fallback only to grant holders would close the HR owner's case alone: a
-- manager step is rightly decided by a manager without the grant (0066 lets them decide on the record they may see),
-- and a reassignment or a later grant change would reopen the gap. So the tables are closed instead:
--
-- * bp_instance_read and bp_task_read (0009) now use core_bp_direct_read(): the initiator as before; an assignee
--   only when the process carries no pay (hr_task_carries_pay, 0066). Postgres has no per-row column mask, so the
--   whole row of a pay-carrying process is withheld from a non-initiator, not four of its columns. Processes that
--   carry no pay are read exactly as before.
-- * inbox_my_tasks() (0066) stays the way to see an open task: full and logged for a reader of the pay, pay hidden
--   otherwise.
-- * inbox_process_tasks(instance) is the new read of one process for anyone involved in it (the initiator, an
--   assignee past or present, or someone who may decide one of its open tasks): every task with its step, status and
--   decision, and the summary, diff, context, comment and request only when hr_task_pay_shown() says the caller may
--   read the pay, which logs the read (SEC-008). A process without pay is shown in full. Not involved: no rows.
--   A past assignee is whoever a task names besides its current assignee: the person it would normally have gone to
--   or was moved away from (normal_assignee_person_id, 0011 and 0064) and whoever decided it (decided_by, a delegate
--   included). bp_task keeps no other history, so someone a task passed through twice removed is not involved.
--
-- core_bp_involved() is unchanged: it still says who takes part (agent runs, drafts, the self-service overview, the
-- reassignment log), and none of those return the pay columns.

create function core_bp_direct_read(p_instance uuid) returns boolean language sql stable security definer as $$
  select exists (select 1 from bp_instance i
                 where i.id = p_instance
                   and (i.initiator_person_id = core_person_id()
                        or (not hr_task_carries_pay(i)
                            and exists (select 1 from bp_task t
                                        where t.bp_instance_id = i.id and t.assignee_person_id = core_person_id()))))
$$;
comment on function core_bp_direct_read(uuid) is
  'HR-034: whether the caller may select the process''s bp_instance and bp_task rows directly: its initiator, or an assignee of one of its tasks when the process carries no pay. A pay-carrying process is read by others through inbox_my_tasks() and inbox_process_tasks(), which check the compensation grant and log.';

drop policy bp_instance_read on bp_instance;
create policy bp_instance_read on bp_instance for select to core_app using (core_bp_direct_read(id));
drop policy bp_task_read on bp_task;
create policy bp_task_read on bp_task for select to core_app using (core_bp_direct_read(bp_instance_id));

create function inbox_process_tasks(p_instance uuid)
returns table (task_id uuid, bp_instance_id uuid, bp_type text, process_status text, step_key text, step_type text,
               status text, assignee_person_id uuid, assignee_role text, decided_by uuid, decided_at timestamptz,
               created_at timestamptz, due_at timestamptz, carries_pay boolean, pay_shown boolean, summary text,
               diff jsonb, context jsonb, comment text, input jsonb)
language plpgsql volatile security definer as $$
declare me uuid := core_person_id(); i bp_instance; shown boolean;
begin
  if me is null then
    raise exception 'inbox_process_tasks: no signed-in person' using errcode = 'insufficient_privilege';
  end if;
  select * into i from bp_instance b where b.id = p_instance;
  -- Involved: the initiator, an assignee of any of its tasks now or before (the task's normal assignee, kept when it
  -- fell back or moved from a leaver, and whoever decided it), or someone who may decide one of its open tasks today
  -- (a role holder or a delegate). Anyone else gets no rows, the same as for an id that does not exist.
  if i.id is null
     or not (i.initiator_person_id = me
             or exists (select 1 from bp_task t where t.bp_instance_id = i.id
                          and me in (t.assignee_person_id, t.normal_assignee_person_id, t.decided_by))
             or exists (select 1 from bp_task t cross join lateral inbox_access(t.id, me) a
                        where t.bp_instance_id = i.id and t.status = 'open' and a.allowed)) then
    return;
  end if;
  -- Once per call: true for a process without pay; for one with pay, true only for a reader of it, and logged.
  shown := hr_task_pay_shown(i);
  return query
  select t.id, i.id, i.bp_type, i.status, t.step_key, t.step_type, t.status, t.assignee_person_id, t.assignee_role,
         t.decided_by, t.decided_at, t.created_at, t.due_at, hr_task_carries_pay(i), shown,
         case when shown then t.summary end, case when shown then t.diff end, case when shown then t.context end,
         case when shown then t.comment end, case when shown then i.input end
  from bp_task t where t.bp_instance_id = i.id
  order by t.created_at, t.id;
end $$;
comment on function inbox_process_tasks(uuid) is
  'HR-034: the tasks of one process for someone involved in it (initiator, an assignee now or before (the normal assignee or whoever decided), or a person who may decide an open task): step, status and decision always; summary, diff, context, comment and the request only when the process carries no pay or the caller may read the worker''s pay, and that read is logged (SEC-008). No rows for anyone else.';

do $$ declare f text; begin
  foreach f in array array['core_bp_direct_read(uuid)', 'inbox_process_tasks(uuid)'] loop
    execute format('alter function %s set search_path = %I, pg_temp', f, current_schema());
    execute format('revoke execute on function %s from public', f);
    execute format('grant execute on function %s to core_app', f);
  end loop;
end $$;
