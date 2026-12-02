import pandas as pd, re, json, sys, collections, os
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
df = pd.read_excel(src, header=2)
# Rename by header text, not position, so a reordered or renamed column in a new export fails loudly.
HEADERS = {
 'Catalog':'catalog', 'Schema':'schema', 'Table':'table', 'Business Object for Table':'business_object',
 'Table Domain(s)':'table_domains', 'Column':'column', 'Fully Qualified Column Identifier':'fqcn',
 'Field for Column':'field', 'Data Type':'data_type', 'Field Description':'description',
 'Column Domain(s)':'column_domains', 'Key':'key', 'Reference Table(s)':'ref_tables',
 'Eligible for Materialization in Data Lake':'dl_eligible', 'Opted in for Data Lake':'dl_opted',
}
missing = [h for h in HEADERS if h not in df.columns]
extra = [h for h in df.columns if h not in HEADERS]
if missing or extra:
    sys.exit(f'catalog headers changed (expected on row 3): missing={missing} unexpected={extra}')
df = df.rename(columns=HEADERS)[list(HEADERS.values())]
def split(v): return [x.strip() for x in str(v).split('\n') if x.strip()] if pd.notna(v) else []

# (area, subarea, regex) checked in order against domain names, then table name
RULES = [
 ('PSA','Projects & Resourcing', r'\bproject|resource plan|staffing model|engagement|timesheet|time entry|billable|work package|milestone'),
 ('Student','Student', r'student|admission|academic|curriculum|course|financial aid|enrollment|instructor|cohort|prospect|athletic|transcript|gpa|registration|housing|holds data|program of study|committee|appointee|endowment|faculty|tenure'),
 ('HR','Payroll', r'payroll|pay group|pay component|pay run|run category|earning|deduction|tax filing|w-2|withholding|pay calculation|paycheck'),
 ('HR','Compensation & Benefits', r'compensation|benefit|stock|bonus|merit|salary|allowance|grade profile|pay plan|retirement|dependent|beneficiar'),
 ('HR','Time & Absence', r'time off|leave of absence|absence|time tracking|schedul|shift|time clock|accrual(?!s)|holiday|work schedule|time entry code|calendar event'),
 ('HR','Recruiting', r'candidate|recruit|job application|job posting|requisition data|pre-hire|interview|offer|referral|talent pool|campaign'),
 ('HR','Talent & Learning', r'learning|talent|performance|goal|skill|competenc|certification|succession|review|feedback|development|career|mentor|survey|questionnaire|education|course offering'),
 ('HR','Core HR', r'worker|person data|personal data|employee|contingent|position|job profile|job family|job information|staffing|hire|terminat|organization|supervisory|location|management level|job classification|headcount|onboarding|help case|contact information|emergency|citizenship|ethnicity|gender|pronoun|disabilit|military|visa|passport|identification|national id|work shift'),
 ('Finance','Procurement & AP', r'supplier|procure|purchase|requisition|receipt|catalog|punchout|ad hoc payment|miscellaneous pay|1099|invoice payment'),
 ('Finance','Expenses', r'expense|procurement card|travel|spend'),
 ('Finance','Customers & AR', r'customer|billing|revenue|sales|invoice|contract|collection|dunning|price list|sale item|order fulfil'),
 ('Finance','Banking & Settlement', r'bank|settlement|payment|cash|treasury|investment|debt|average daily balance|intercompany'),
 ('Finance','Assets & Inventory', r'asset|inventory|stock request|replenish|serial number|lease|shipping|storage location|item'),
 ('Finance','Grants & Awards', r'grant|award|sponsor|gift|fund\b|charge control'),
 ('Finance','Accounting & GL', r'ledger|journal|account|budget|allocation|worktag|cost center|company|fiscal|currency|tax|consolidat|close|financial|spend categor|book'),
 ('Platform','Security & Platform', r'security|business process|integration|custom object|audit|account monitoring|workday account|quicklink|report|business view|lodestar|oms|tenant|notification|delegation|archive'),
]
GENERIC = {'Public Reporting Items','Audits: Workday Support','Internal Requests (public)'}
OVERRIDES = [
 (r'^custom_worktag|^region$|^currency|^accounting_worktag|^company$|^appropriation', ('Finance','Accounting & GL')),
 (r'resource_pool|^opportunity|^quote$|^initiative$', ('PSA','Projects & Resourcing')),
 (r'^credit_card|^merchant_code|^hotel_details|^ticket_details', ('Finance','Expenses')),
 (r'^investor$|^loan$|^netting_rule', ('Finance','Banking & Settlement')),
 (r'^journey|^work_relationship_type|^is_people_manager|^language_ability|^work_function', ('HR','Core HR')),
]
def classify(table, bo, doms):
    for rx, res in OVERRIDES:
        if re.search(rx, table): return res
    texts = [d for d in doms if d not in GENERIC] + [bo or '', table.replace('_',' ')]
    for area, sub, rx in RULES:
        for tx in texts:
            if re.search(rx, tx, re.I): return area, sub
    return 'Shared','Reference & Lookups'

tabs = []
for tname, g in df.groupby('table', sort=True):
    r = g.iloc[0]
    doms = split(r.table_domains)
    area, sub = classify(tname, str(r.business_object), doms)
    pk = g[g.key=='PK']['column'].tolist()
    tabs.append(dict(table=tname, business_object=r.business_object, area=area, subarea=sub,
        n_columns=len(g), n_fk=int(g.key.isin(['FK','FK[]']).sum()), pk=','.join(pk),
        domains=doms, n_domains=len(doms)))
T = pd.DataFrame(tabs)

cols = df[['table','column','field','data_type','description','key','dl_eligible','dl_opted']].copy()
cols['description'] = ''   # MAP-032: Workday's text never reaches data/; pipeline/summaries.py writes our own
cols['column_domains'] = df.column_domains.map(split)
cols['ref_tables'] = df.ref_tables.map(split)
cols['ordinal'] = cols.groupby('table').cumcount()

rels=[]
for _, r in df[df.key.isin(['FK','FK[]'])].iterrows():
    refs = split(r.ref_tables)
    for t in refs:
        rels.append(dict(from_table=r.table, from_column=r.column, to_table=t, many=(r.key=='FK[]'), polymorphic=len(refs)>1))
R = pd.DataFrame(rels)
area = dict(zip(T.table, T.area))
R['from_area'] = R.from_table.map(area); R['to_area'] = R.to_table.map(area).fillna('External')

D=[]
for _, r in T.iterrows():
    for d in r.domains: D.append(dict(domain=d, kind=d.split(':')[0].strip() if ':' in d else 'Other', level='table', table=r.table, column=None))
for _, r in cols.iterrows():
    for d in r.column_domains:
        if d in GENERIC: continue
        D.append(dict(domain=d, kind=d.split(':')[0].strip() if ':' in d else 'Other', level='column', table=r.table, column=r.column))
Dm = pd.DataFrame(D)

# inbound/outbound counts for "centrality"
inb = R.groupby('to_table').from_table.nunique(); outb = R.groupby('from_table').to_table.nunique()
T['inbound']=T.table.map(inb).fillna(0).astype(int); T['outbound']=T.table.map(outb).fillna(0).astype(int)

for name, frame in [('tables',T),('columns',cols),('relationships',R),('domains',Dm)]:
    frame = frame.rename(columns={'table':'table_name','column':'column_name'})
    if name in ('relationships', 'domains'):   # MAP-004: catalog facts, read straight from the export
        frame = frame.assign(source='catalog', confidence='high')
    frame.to_parquet(f'{out}/{name}.parquet', index=False, compression='zstd')
print(T.groupby(['area','subarea']).size().to_string())
print(len(R), len(Dm))
