-- Supervisory orgs and cost centers, with the depth below the top of their tree.
select o.id as org_unit_id, o.org_type, o.code as org_code, o.name as org_name, o.company_id, o.parent_id as parent_org_unit_id,
       o.manager_position_id,
       (select max(k.depth) from core_org_closure k where k.descendant_id = o.id) as org_depth
from core_org_unit o
where o.org_type in ('supervisory', 'cost_center')
