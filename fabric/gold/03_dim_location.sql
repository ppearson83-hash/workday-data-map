-- Work locations (org units of type location).
select o.id as location_id, o.code as location_code, o.name as location_name
from core_org_unit o
where o.org_type = 'location'
