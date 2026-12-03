-- PSA-001: from a consultant to their bill rate and cost rate in one query.
-- worker (core person + employment, PSA worker_profile) -> resource_assignment -> project -> contract_line
-- -> rate_card_line for the assignment's role. Margin is bill rate less cost rate per hour.
-- SEC-030: run as the database owner (a report). Signed in through core_app the cost_rate column is refused; one
-- person's cost rate comes from v_worker_cost, which shows it only to that person and to roles with the compensation grant.
-- psql -v worker_number=PSA-0001 -f blueprint/psa/queries/consultant_rates.sql   (search_path must include psa)
select e.worker_number, p.preferred_name, pj.code as project, r.name as role,
       rl.rate as bill_rate, wp.cost_rate, rl.rate - wp.cost_rate as margin_per_hour,
       round(100 * (rl.rate - wp.cost_rate) / nullif(rl.rate, 0), 1) as margin_pct
from worker_profile wp
join employment e on e.id = wp.employment_id
join person p on p.id = e.person_id
join resource_assignment ra on ra.employment_id = e.id
join project pj on pj.id = ra.project_id
join project_role r on r.id = ra.project_role_id
join contract_line cl on cl.project_id = pj.id
join rate_card_line rl on rl.rate_card_id = cl.rate_card_id and rl.project_role_id = ra.project_role_id
where e.worker_number = :'worker_number'
order by pj.code;
