import pandas as pd, re, sys
SEG_AREA = {
 'HR': ['Absence Management','Advanced Compensation','Benefits','Benefits Administration','Benefits Partner Program Integrations','ACA Partner Integrations','Career and Development Planning','Compensation','Compensation Review','Contact Information','Core Compensation','Core Payroll','Flex Team','Human Resources','Jobs & Positions','Journeys','Learning','Learning Core','Moments','Org Studio','Organizations and Roles','Payroll','Payroll AUS','Payroll CAN','Payroll FRA','Payroll GBR','Payroll Interface','Performance Enablement','Performance Management','Personal Data','Recruiting','Scheduling','Staffing','Talent','Talent Pipeline','Time Off and Leave','Time Tracking','USA Payroll','Worker Profile and Skills','Workforce Planning','Help'],
 'Finance': ['Cash Management','Common Financial Management','Customer Accounts','Customers','Expenses','Financial Management','Inventory','Procurement','Resource Management','Revenue Management','Settlement Services','Supplier Accounts','Supplier Contracts'],
 'PSA': ['Professional Services Automation','Project Billing','Project Tracking','Projects'],
}
seg2area = {s:a for a,ss in SEG_AREA.items() for s in ss}
VERBS = {'get','put','find','create','update','delete','remove','submit','import','cancel','add','assign','approve','request','change','end','start','close','resume','set','post','patch','edit','manage','maintain','reopen','reverse','rescind','process','launch','load','hire','terminate','move','promote','transfer','correct','generate','send','validate','run','hold','release','reassign','decline','complete','initiate','mass','retrieve','search','list','view','record','sync'}
def singular(w):
    if w.endswith('ies'): return w[:-3]+'y'
    if w.endswith('ses') or w.endswith('xes'): return w[:-2]
    if w.endswith('s') and not w.endswith('ss'): return w[:-1]
    return w
def parse(name, seg):
    n = re.sub(r'([a-z])([A-Z])', r'\1_\2', name).lower()
    slug = re.sub(r'[^a-z0-9]+','_', seg.lower()).strip('_')
    if n.startswith(slug+'_'): n = n[len(slug)+1:]
    n = re.sub(r'__.*$','',n)
    toks = [t for t in n.split('_') if t]
    verb = toks[0] if toks and toks[0] in VERBS else ''
    obj = toks[1:] if verb else toks
    if verb=='find' and obj[:1]==['common']: obj=obj[1:]
    return verb, obj
def match(obj, tables):
    """([table], how): how is 'exact' when the whole object names the table, 'partial' when words were dropped."""
    for i in range(len(obj)):           # drop leading words
        for j in range(len(obj), i, -1):  # drop trailing words
            words = obj[i:j]
            for cand in ('_'.join(words), '_'.join(words[:-1]+[singular(words[-1])])):
                if cand in tables: return [cand], ('exact' if (i, j) == (0, len(obj)) else 'partial')
    return [], 'none'
# MAP-004: the operation -> table link is name matching, so every row is source 'inferred';
# a whole-object match is medium confidence, a match after dropping words (or none) is low.
CONF = {'exact': 'medium', 'partial': 'low', 'none': 'low'}
def main(src, tables_file, out):
  apis = pd.read_csv(src); tables = set(pd.read_parquet(tables_file).table_name)
  rows=[]
  for r in apis.itertuples():
    verb, obj = parse(r.name, r.segment)
    tabs, how = match(obj, tables)
    rows.append(dict(name=r.name, segment=r.segment, read_only=bool(r.read_only), verb=verb or 'other', object=' '.join(obj), area=seg2area.get(r.segment,'Platform'), tables=tabs,
                     table_match=how, source='inferred', confidence=CONF[how]))
  A = pd.DataFrame(rows)
  A.to_parquet(out, index=False, compression='zstd')
  print(len(A), 'name-matched', (A.tables.str.len()>0).sum()); print(A.area.value_counts().to_string())
  # MAP-005: the scored, sourced operation -> table map replaces these name-match candidates (pipeline/op_table_map.py)

if __name__ == '__main__':
  main(*sys.argv[1:4])
