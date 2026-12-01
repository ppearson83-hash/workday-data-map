"""Write mcp/test/expected_counts.json: row counts computed directly with DuckDB over data/*.parquet.
The node tests page each matching tool call to the end and compare. Needs: pip install duckdb"""
import duckdb, json, os
R = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(R, 'data')
c = lambda sql: duckdb.sql(sql.replace('$D', D)).fetchall()[0][0]
TABLES = ['worker', 'project', 'customer_contract', 'job_requisition', 'position_restrictions', 'customer_invoice']
out = []
for t in TABLES:
    out.append(dict(tool='describe_table', args=dict(table=t, section='columns'), count=c(f"select count(*) from '$D/columns.parquet' where table_name='{t}'")))
    out.append(dict(tool='describe_table', args=dict(table=t, section='relationships_out'), count=c(f"select count(*) from '$D/relationships.parquet' where from_table='{t}'")))
    out.append(dict(tool='describe_table', args=dict(table=t, section='relationships_in'), count=c(f"select count(*) from '$D/relationships.parquet' where to_table='{t}'")))
    out.append(dict(tool='describe_table', args=dict(table=t, section='domains'), count=c(f"select count(*) from '$D/domains.parquet' where table_name='{t}'")))
    out.append(dict(tool='describe_table', args=dict(table=t, section='operations'), count=c(f"select count(*) from '$D/apis.parquet' where list_contains(tables, '{t}')")))
out.append(dict(tool='find_object', args=dict(query='worker', kinds=['table']), count=c(
    "select count(*) from '$D/tables.parquet' where regexp_replace(lower(table_name),'[^a-z0-9]+',' ','g') like '%worker%' or regexp_replace(lower(business_object),'[^a-z0-9]+',' ','g') like '%worker%'")))
out.append(dict(tool='find_object', args=dict(query='hire date', kinds=['column']), count=c(
    "select count(*) from '$D/columns.parquet' where trim(regexp_replace(lower(column_name),'[^a-z0-9]+',' ','g')) like '%hire date%' or trim(regexp_replace(lower(field),'[^a-z0-9]+',' ','g')) like '%hire date%'")))
json.dump(out, open(os.path.join(R, 'mcp', 'test', 'expected_counts.json'), 'w'), indent=1)
print(len(out), 'expected counts written')
