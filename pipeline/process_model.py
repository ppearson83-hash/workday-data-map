"""Build data/process_model.json: the L1 to L5 process hierarchy behind the Process map tab (procmap.js).

L1 value chain (APQC PCF style)  >  L2 process group  >  L3 Workday business process
  >  L4 steps as a BPMN-style swimlane (lanes are security groups shown as personas, pooled by department)
  >  L5 task card per step (who, what, data, APIs, control, work instruction).

Plus hand-offs between processes (triggers, sub-processes, shared data objects) and computed insights at every level.

Inputs are the published, tenant-free data in data/ (processes, process_steps, process_tables, process_apis,
security_groups, tables, columns, apis) and the KB snapshot's trigger and sub-process columns. Nothing tenant-specific
is read, so the output is safe to publish (SEC-003): lanes are Workday-standard or typical security group names.

Deterministic: sorted keys, no timestamps.  Usage: python3 pipeline/process_model.py data
"""
import json, os, re, sys
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from kb import snapshot

out = sys.argv[1] if len(sys.argv) > 1 else 'data'
rd = lambda n: pd.read_parquet(f'{out}/{n}.parquet')
P, ST, PT, PA = rd('processes'), rd('process_steps'), rd('process_tables'), rd('process_apis')
TB, COLS, APIS = rd('tables'), rd('columns'), rd('apis')
clean = lambda v: '' if v is None or (isinstance(v, float) and v != v) else str(v).strip()
def split(s, sep=r'\s*[|;]\s*'): return [x.strip() for x in re.split(sep, clean(s)) if x.strip()]

# ---------------------------------------------------------------- L1 / L2 taxonomy
L1 = [
  dict(id='h2r', name='Hire to Retire', area='HR', pcf='APQC 7.0 Develop and Manage Human Capital',
       why='Every other value chain runs on people data. Who works here, in which organisation, on what pay, decides cost centres, approvers and security for everything else.'),
  dict(id='p2p', name='Procure to Pay', area='Finance', pcf='APQC 4.0 / 9.6 Source, Procure and Pay',
       why='Most of the cash that leaves the company goes through here. Weak controls show up as duplicate payments, maverick spend and late-payment penalties.'),
  dict(id='q2c', name='Quote to Cash', area='Finance', pcf='APQC 3.0 / 9.2 Sell, Bill and Collect',
       why='Revenue is only real once it is invoiced, recognised and collected. Hand-off gaps here show up as unbilled work and aged debt.'),
  dict(id='p2pr', name='Project to Profit', area='PSA', pcf='APQC 5.0 Deliver Services',
       why='Services firms sell time. Plans, staffing and time capture decide margin, so gaps here leak revenue that never gets billed.'),
  dict(id='a2r', name='Acquire to Retire', area='Finance', pcf='APQC 9.7 Manage Fixed Assets',
       why='Assets carry depreciation, tax and audit exposure for years. Missed disposals and transfers distort the balance sheet.'),
  dict(id='r2r', name='Record to Report', area='Finance', pcf='APQC 9.3 / 9.4 Perform General Accounting and Reporting',
       why='Where every other chain lands. Close speed and reconciliation quality depend on how cleanly the others hand their entries over.'),
  dict(id='p2perf', name='Plan to Perform', area='Finance', pcf='APQC 9.1 Perform Planning and Management Accounting',
       why='Budgets set the limits that procurement, hiring and projects are checked against. Stale budgets make those checks meaningless.'),
]
# (area, subarea) -> (L1 id, L2 display name, order)
L2MAP = {
  ('HR','Recruiting'):('h2r','Attract and recruit',1), ('HR','Onboarding'):('h2r','Onboard',2),
  ('HR','Staffing'):('h2r','Manage workforce changes',3), ('HR','Organizations'):('h2r','Design organisation',4),
  ('HR','Personal Data'):('h2r','Maintain worker data',5), ('HR','Contact Information'):('h2r','Maintain worker data',5),
  ('HR','Compensation'):('h2r','Reward',6), ('HR','Benefits'):('h2r','Reward',6),
  ('HR','Absence'):('h2r','Time off and leave',7), ('HR','Talent'):('h2r','Develop talent',8), ('HR','Payroll'):('h2r','Pay',9),
  ('Finance','Procurement'):('p2p','Requisition and buy',1), ('Finance','Ap Suppliers'):('p2p','Manage suppliers and invoices',2),
  ('Finance','Expenses'):('p2p','Expenses',3), ('Finance','Banking Settlement'):('r2r','Bank, settle and pay',2),
  ('Finance','Ar Customers'):('q2c','Invoice and collect',3), ('PSA','Ar Customers'):('q2c','Invoice and collect',3),
  ('PSA','Customer Contracts'):('q2c','Contract and price',1), ('PSA','Billing'):('q2c','Bill',2),
  ('PSA','Revenue Recognition'):('q2c','Recognise revenue',4),
  ('PSA','Projects'):('p2pr','Set up projects',1), ('PSA','Project Planning'):('p2pr','Plan projects',2),
  ('PSA','Resource Management'):('p2pr','Staff projects',3), ('PSA','Time Tracking'):('p2pr','Capture time',4),
  ('PSA','Project Costing'):('p2pr','Cost projects',5), ('PSA','Projects Grants'):('p2pr','Manage grants',6),
  ('Finance','Assets'):('a2r','Register and maintain assets',1),
  ('Finance','Gl Accounting'):('r2r','Account and close',1), ('Finance','Budgets'):('p2perf','Budget and check',1),
  ('HR','Offboarding'):('h2r','Offboard',10), ('Finance','Revenue Recognition'):('q2c','Recognise revenue',4),
}
# MAP-008 review: processes whose KB subarea or type name puts them in the wrong lifecycle stage
BP_SUBAREA = {'offboarding': 'Offboarding', 'create_project': 'Projects', 'project_budget_event': 'Projects',
              'recognize_revenue': 'Revenue Recognition', 'revenue_recognition_schedule_event': 'Revenue Recognition',
              'revenue_recognition_installment_event': 'Revenue Recognition',
              'customer_contract_asset_liability_reclass_journal_event': 'Revenue Recognition',
              'supplier_lease_contract_cancellation_event': 'Ap Suppliers'}
# Finance BPs listed only by their Workday-delivered type name have no subarea: place them by name
NAME_RULES = [(r'\basset|\blease\b', 'Assets'), (r'budget|forecast|\bplan', 'Budgets'), (r'expense|procurement card|spend authorization', 'Expenses'),
              (r'requisition|purchase|receipt|receiving|procure|catalog|sourcing|rfq|bid', 'Procurement'),
              (r'supplier|1099|vendor', 'Ap Suppliers'), (r'customer|billing|revenue|sales|dunning|collection|credit', 'Ar Customers'),
              (r'bank|payment|settlement|cash|deposit|remittance|investment|debt|treasury', 'Banking Settlement')]
def infer_subarea(name):
    for pat, sub in NAME_RULES:
        if re.search(pat, name, re.I): return sub
    return 'Gl Accounting'
def l2_id(l1, name): return f'{l1}.{re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")}'

# ---------------------------------------------------------------- personas and departments
DEPTS = [  # (id, label, keywords) checked in order; first match wins
  ('system', 'Workday (system)', ['integration system', 'business process execution', 'issg', 'workday (system)']),
  ('external', 'External parties', ['candidate', 'pre-hire', 'supplier contact', 'customer contact']),
  ('self', 'Employees (self-service)', ['as self', 'all employees', 'project team member']),
  ('line', 'Line managers', ['manager (chain)', 'cost center manager', 'hiring manager', 'matrix manager']),
  ('ta', 'Talent acquisition', ['recruit', 'interview']),
  ('payroll', 'Payroll', ['payroll']),
  ('projects', 'Projects and delivery', ['project', 'resource manager', 'services coordinator', 'principal investigator', 'time tracking']),
  ('sales', 'Sales', ['sales', 'deal desk']),
  ('billing', 'Billing and revenue', ['billing', 'revenue', 'customer', 'collector', 'contract specialist', 'receivable', 'award contract']),
  ('procure', 'Procurement and AP', ['procure', 'buyer', 'purchas', 'supplier', 'payable', 'expense', 'receiver', '1099', 'procurement card']),
  ('treasury', 'Treasury', ['cash', 'treasur', 'bank', 'settlement']),
  ('finance', 'Finance and accounting', ['internal service provider', 'account', 'controller', 'finance', 'budget', 'asset', 'tax', 'grant', 'auditor']),
  ('hr', 'HR', ['hr ', 'hr', 'benefit', 'compensation', 'absence', 'talent', 'onboarding', 'learning', 'organization', 'position']),
  ('it', 'IT and facilities', ['it support', 'facilities', 'security', 'workday support']),
]
DEPT_LABEL = {d: l for d, l, _ in DEPTS}
DEPT_LABEL['line'] = 'Line managers'
def dept_of(g):
    s = g.lower()
    if s in ('manager', 'management chain', 'manager / management chain') or s.startswith('manager'): return 'line'
    for d, _, kws in DEPTS:
        if d == 'sales' and 'supplier' in s: return 'procure'   # supplier contract/invoice roles before billing's 'contract'
        if any(k in s for k in kws): return d
    return 'line' if 'manager' in s else 'other'
DEPT_LABEL['other'] = 'Other roles'
def persona(g):
    g = re.sub(r'\s*\((?!chain)[^)]*\)', '', clean(g)).strip()
    if not g or g.lower() in ('none', 'n/a', '-'): g = 'Initiator'
    g = re.sub(r'\bas self(-service)?\b', 'As Self', g, flags=re.I)
    if dept_of(g) == 'system': return 'Workday (system)'
    return g
DEPT_ORDER = ['external', 'self', 'line', 'sales', 'ta', 'hr', 'payroll', 'projects', 'billing', 'procure', 'treasury', 'finance', 'it', 'other', 'system']

# all known group names, longest first, for spotting a named role inside free-text step names
KNOWN_GROUPS = sorted({re.sub(r'\s*\(.*?\)', '', g).strip() for g in rd('security_groups').group_name if 'example' not in g.lower()}
                      | {'Controller', 'Accounting Manager', 'Manager', 'Project Manager', 'Deal Desk'}, key=len, reverse=True)
def named_group(text):
    for g in KNOWN_GROUPS:
        if len(g) > 4 and re.search(r'\b' + re.escape(g) + r'\b', text, re.I): return g
    return None

# ---------------------------------------------------------------- step typing
AUTO = {'system', 'integration', 'notification'}
def step_kind(text, i):
    s = text.lower()
    if i == 0: return 'initiation'
    if s.startswith('initiat'): return 'subprocess' if resolve(re.sub(r'^initiat\w*\s*', '', text, flags=re.I)) else 'action'
    if 'to do' in s or 'to-do' in s: return 'to-do'
    if 'approv' in s: return 'approval'
    if s.startswith('review') or ' review' in s: return 'review'
    if 'notif' in s or 'email' in s: return 'notification'
    if re.search(r'\b(check|service|generate|post|auto|run|match|integration|calculate|sync|create .*account|system)\b', s): return 'system'
    if 'sub step' in s or 'subprocess' in s or 'sub-process' in s: return 'subprocess'
    if re.match(r'(completion|complete|done)\b', s): return 'completion'
    return 'action'

HR_KIND = {'initiation': 'initiation', 'approval': 'approval', 'review': 'review', 'to-do': 'to-do',
           'integration': 'integration', 'notification': 'notification', 'subprocess': 'subprocess'}

# ---------------------------------------------------------------- per-BP data
ptab = defaultdict(list)
for r in PT.itertuples(): ptab[r.bp_id].append((r.table_name, r.access))
papi = defaultdict(list)
for r in PA.itertuples(): papi[r.bp_id].append(r.op_id)
api_ro = {r.name: bool(r.read_only) for r in APIS.itertuples()}
WRITE_RE = re.compile(r'\.(Put|Submit|Create|Hire|Change|Edit|Import|Add|Request|Assign|Terminate|Move|Approve|Cancel|Update|Record|Start|Close|Award|Adjust|Manage|Maintain)_')
def is_write(op): return (not api_ro.get(op, False)) and bool(WRITE_RE.search('.' + op.split('.', 1)[-1])) if '.' in op else not api_ro.get(op, True)
hr_steps = defaultdict(list)
for r in ST.itertuples(): hr_steps[r.bp_id].append(r)
name2bp = {}
for r in P.itertuples():
    name2bp.setdefault(r.name.lower(), r.bp_id); name2bp.setdefault(r.bp_id, r.bp_id)

# key fields per table for L5 cards (PK/FK first, then the first few business fields)
fields = {}
used_tables = {t for v in ptab.values() for t, _ in v}
for t, g in COLS[COLS.table_name.isin(used_tables)].groupby('table_name'):
    g = g.sort_values('ordinal')
    keys = g[g.key.isin(['PK', 'FK'])].head(3); rest = g[~g.key.isin(['PK', 'FK', 'FK[]'])].head(4)
    fields[t] = [dict(f=clean(r.field) or r.column_name, k=clean(r.key)) for r in pd.concat([keys, rest]).itertuples()]
tarea = dict(zip(TB.table_name, TB.area))

# KB hand-off columns (triggers_next, subprocesses) from the snapshot (public KB copies, tenant columns stripped)
kb_links = []
for d in ('finance', 'psa'):
    k = pd.read_csv(snapshot.path(d, 'business_processes/business_processes.csv'))
    for r in k.itertuples():
        for x in split(getattr(r, 'triggers_next', '')): kb_links.append((r.bp_id, x, 'triggers'))
        for x in split(getattr(r, 'subprocesses', '')): kb_links.append((r.bp_id, x, 'subprocess'))
hk = pd.read_csv(snapshot.path('hr', 'data/business_processes_hr.csv'))
for r in hk.itertuples():
    for x in split(r.subprocesses): kb_links.append((r.bp_id, x, 'subprocess'))
def resolve(x):
    x0 = re.sub(r'\s*\(.*?\)', '', x).strip().lower()
    for cand in (x.lower(), x0, x0 + ' event', re.sub(r'[^a-z0-9]+', '_', x0).strip('_')):
        if cand in name2bp: return name2bp[cand]
    return None

GENERIC = {'Initiator': 'Process owner', 'Approver (BP policy)': 'Approver per BP policy'}
HOME = {'h2r': 'hr', 'p2p': 'procure', 'q2c': 'billing', 'p2pr': 'projects', 'a2r': 'finance', 'r2r': 'finance', 'p2perf': 'finance'}
def build_steps(r, l1):
    """Return (steps, provenance) for one BP: each step has id, name, kind, lane, auto flag."""
    inits = [persona(g) for g in split(r.initiators)] or ['Initiator']
    apprs = [persona(g) for g in split(r.approvers)]
    out, prov = [], 'docs'
    if r.bp_id in hr_steps:
        for i, s in enumerate(sorted(hr_steps[r.bp_id], key=lambda s: s.step_order)):
            kind = HR_KIND.get(clean(s.step_type), 'action')
            lane = persona(s.group) if clean(s.group) else (inits[0] if kind == 'initiation' else (apprs[0] if apprs else 'Approver'))
            if kind == 'integration': lane = 'Workday (system)'
            out.append(dict(name=clean(s.step_name), kind=kind, lane=lane))
    elif clean(r.steps):
        parts = [p.strip() for p in re.split(r'(?<!-)\s*>\s*', r.steps) if p.strip()]
        for i, p in enumerate(parts):
            kind = step_kind(p, i)
            g = named_group(p)
            if kind == 'initiation': lane = persona(g) if g and g != 'Manager' else inits[0]
            elif kind in ('approval', 'review'): lane = persona(g) if g else (apprs[0] if apprs else 'Approver (BP policy)')
            elif kind in ('system', 'notification', 'completion'): lane = 'Workday (system)'
            elif kind == 'to-do': lane = persona(g) if g else inits[0]
            else: lane = persona(g) if g else inits[0]
            out.append(dict(name=p, kind=kind, lane=lane))
        if 'inferred' in clean(r.source_note) or r.source == 'inferred': prov = 'inferred'   # MAP-004: source is the contract value, source_note the KB's text
    else:
        prov = 'pattern'
        out = [dict(name=f'Initiate {r.name}', kind='initiation', lane=inits[0]),
               dict(name='Approval (per BP policy)', kind='approval', lane=apprs[0] if apprs else 'Approver (BP policy)'),
               dict(name='Complete and update records', kind='completion', lane='Workday (system)')]
    for i, s in enumerate(out):
        s['id'] = f's{i+1}'
        link = resolve(re.sub(r'^(initiat\w*|run|start)\s*', '', s['name'], flags=re.I)) if i else None
        if link and link != r.bp_id: s['link'] = link
        s['auto'] = s['kind'] in AUTO or s['lane'] == 'Workday (system)'
        s['offline'] = s['kind'] == 'to-do'
        s['dept'] = 'system' if s['auto'] and s['lane'] == 'Workday (system)' else dept_of(s['lane'])
        if s['dept'] == 'other' and s['lane'] in GENERIC:   # no named role: the chain's home department
            s['dept'] = HOME[l1]; s['lane'] = f"{GENERIC[s['lane']]} ({DEPT_LABEL[HOME[l1]]})"
    prev = None   # a hand-off is a change of person between consecutive human steps (automated steps in between don't reset it)
    for s in out:
        s['handoff'] = False
        if not s['auto']:
            s['handoff'] = prev is not None and prev != s['lane']; prev = s['lane']
    return out, prov

VERB = {'initiation': 'starts', 'approval': 'approves', 'review': 'reviews', 'to-do': 'completes a to-do for',
        'action': 'carries out', 'subprocess': 'runs a sub-process within', 'completion': 'completes',
        'system': 'runs automatically in', 'integration': 'sends data out of', 'notification': 'notifies people about'}
def l5(bp, s, tabs, ops):
    writes = [t for t, a in tabs if a in ('create', 'update', 'touches')]
    reads = [t for t, a in tabs if a == 'read']
    k = s['kind']
    if k == 'initiation': data, apis = writes[:6], [o for o in ops if is_write(o)][:6]
    elif k in ('approval', 'review'): data, apis = (writes + reads)[:5], ['Business_Process.Approve_Business_Process'] if ops else []
    elif k in ('system', 'completion', 'integration'): data, apis = (writes or reads)[:6], [o for o in ops if not is_write(o)][:4]
    elif k == 'notification': data, apis = writes[:3], []
    else: data, apis = writes[:4], []
    who = s['lane']
    if k == 'initiation':
        wi = f'{who} opens the "{bp["name"]}" task (from a worker, organisation or related action), fills in the required fields and submits. Workday routes it by the business process definition.'
        ctrl = 'Initiation is the audit anchor: who started it, when and with what values is kept in the process history.'
    elif k == 'approval':
        wi = f'{who} opens the item from their Workday inbox, checks the details and attachments, then approves, sends back or denies it. Comments are kept on the event.'
        ctrl = 'Preventive control. Evidence is the approver, timestamp and comment in the process history. Check the initiator cannot also approve.'
    elif k == 'review':
        wi = f'{who} reviews the submitted values in their inbox and can edit them before passing the event on.'
        ctrl = 'Detective control: edits made here are logged, so look for reviews that routinely change values.'
    elif k == 'to-do':
        wi = f'{who} does the work outside Workday (for example a physical task, a document or a call), then marks the to-do done in their inbox.'
        ctrl = 'Weak control: Workday only records the tick, not the work. Add a required attachment or a checklist question.'
    elif s['auto']:
        wi = 'No person involved. Workday runs this step from the business process definition (service step, integration or notification).'
        ctrl = 'Automated control. Monitor failed or stuck events in the process monitor rather than relying on people.'
    else:
        wi = f'{who} completes "{s["name"]}" in Workday as part of the event.'
        ctrl = 'Logged as part of the event history.'
    return dict(verb=VERB.get(k, 'handles'), wi=wi, control=ctrl, tables=data,
                apis=apis, task=re.sub(r'^Initiation\s*\(?|\)$', '', s['name']).strip(' ()') if k == 'initiation' else s['name'])

bps, edges = {}, []
for r in P.sort_values(['area', 'subarea', 'name']).itertuples():
    sub = BP_SUBAREA.get(r.bp_id) or r.subarea or (infer_subarea(r.name) if r.area == 'Finance' else '')
    l1, l2n, _ = L2MAP.get((r.area, sub), ({'HR': 'h2r', 'PSA': 'p2pr'}.get(r.area, 'r2r'), sub or 'Other', 99))
    steps, prov = build_steps(r, l1)
    tabs = sorted(ptab.get(r.bp_id, []))
    ops = sorted(set(papi.get(r.bp_id, [])))
    bp = dict(id=r.bp_id, name=r.name, area=r.area, l1=l1, l2=l2_id(l1, l2n), purpose=clean(r.purpose),
              initiators=[persona(g) for g in split(r.initiators)], approvers=[persona(g) for g in split(r.approvers)],
              provenance=prov, confidence=clean(r.confidence), source=re.sub(r'\s*\(tenant[^)]*\)', '', clean(r.source_note)), steps=steps,
              tables=[dict(t=t, a=a) for t, a in tabs], apis=ops)
    for s in steps: s['l5'] = l5(bp, s, tabs, ops)
    bps[r.bp_id] = bp

# ---------------------------------------------------------------- hand-offs between processes
seen = set()
for a, x, kind in sorted(kb_links):
    b = resolve(x)
    if a in bps and b in bps and a != b and (a, b) not in seen:
        seen.add((a, b)); edges.append(dict(s=a, t=b, kind=kind, via=[]))
writers, readers = defaultdict(set), defaultdict(set)
for bp in bps.values():
    for x in bp['tables']:
        if x['a'] in ('create', 'update', 'touches'): writers[x['t']].add(bp['id'])
        if x['a'] in ('read', 'touches'): readers[x['t']].add(bp['id'])
# master data read by 10+ processes (worker, company, position...) links everything to everything; keep it out of hand-offs
MASTER = sorted(t for t in readers if len(readers[t]) >= 10)
data_pairs = defaultdict(list)
for t in sorted(set(writers) - set(MASTER)):
    for a in sorted(writers[t]):
        for b in sorted(readers[t] | (writers[t] - {a})):
            if a != b and bps[a]['l2'] != bps[b]['l2'] or (a != b and b in readers[t]):
                data_pairs[(a, b)].append(t)
for (a, b), ts in sorted(data_pairs.items()):
    if (a, b) in seen:
        for e in edges:
            if e['s'] == a and e['t'] == b: e['via'] = sorted(set(ts))[:8]
    else:
        edges.append(dict(s=a, t=b, kind='data', via=sorted(set(ts))[:8]))

out_deg, in_deg = Counter(), Counter()
for e in edges:
    out_deg[e['s']] += 1; in_deg[e['t']] += 1
flow_out = defaultdict(list)
for e in edges:
    if e['kind'] != 'data': flow_out[e['s']].append(e['t'])

# ---------------------------------------------------------------- insights
def I(level, title, why): return dict(level=level, title=title, why=why)
def bp_insights(bp):
    st = bp['steps']; ins = []
    human = [s for s in st if not s['auto']]
    hand = sum(1 for s in st if s['handoff'])
    depts = sorted({s['dept'] for s in human})
    approvals = [s for s in st if s['kind'] == 'approval']
    offline = [s for s in st if s['offline']]
    auto = [s for s in st if s['auto']]
    writes = [o for o in bp['apis'] if is_write(o)]
    m = dict(steps=len(st), human=len(human), auto=len(auto), approvals=len(approvals), offline=len(offline),
             handoffs=hand, departments=len(depts), apis=len(bp['apis']), write_apis=len(writes),
             downstream=len(flow_out[bp['id']]), tables=len(bp['tables']))
    if hand >= 3 or len(depts) >= 3:
        ins.append(I('risk', f'{hand} hand-offs across {len(depts)} departments' if len(depts) > 1 else f'{hand} hand-offs within {DEPT_LABEL.get(depts[0], depts[0])}',
            'Every hand-off is a queue: the work sits in someone\'s inbox until they act. Most of a process\'s elapsed time is waiting, so this is where cycle time goes.'))
    elif hand:
        ins.append(I('info', f'{hand} hand-off{"s" if hand > 1 else ""} between people',
            'Short chain. Watch the slowest inbox; one absent approver stalls every event behind it, so set up delegation.'))
    if offline:
        ins.append(I('risk', f'{len(offline)} manual to-do step{"s" if len(offline) > 1 else ""} outside the system',
            'Workday only records that someone ticked the box, not that the work was done. These steps are where audits find gaps and where automation pays off first.'))
    if len(approvals) >= 2:
        ins.append(I('info', f'{len(approvals)} approval layers',
            'Each layer adds waiting time. If an approver almost never sends anything back, the step adds delay without adding control; consider a threshold or condition.'))
    ini = set(bp['initiators']); app = {s['lane'] for s in approvals}
    if (ini & app) - {a for a in app if a.startswith('Approver per')}:
        ins.append(I('risk', 'The same role can start and approve',
            f'{", ".join(sorted(ini & app))} appears as both initiator and approver. Without "initiator cannot approve" in the BP policy, one person can push a change through alone (segregation of duties).'))
    if not writes:
        ins.append(I('risk', 'No write API found',
            'Only a person in the Workday UI can start it, so an integration or a replacement system can\'t drive it end to end. Plan a manual workaround or check the newer REST APIs.'))
    elif bp['apis']:
        ins.append(I('good', f'{len(writes)} write API{"s" if len(writes) > 1 else ""} can start it',
            'An integration or agent can drive this process without screen work, which makes it a good automation candidate.'))
    if m['downstream'] >= 2:
        names = [bps[x]['name'] for x in flow_out[bp['id']]][:4]
        ins.append(I('info', f'Starts {m["downstream"]} downstream processes',
            f'Delays and errors here cascade into {", ".join(names)}. Get this one right first.'))
    hot = sorted(((len(readers[x['t']] - {bp['id']}), x['t']) for x in bp['tables'] if x['a'] in ('create', 'update')), reverse=True)
    if hot and hot[0][0] >= 4:
        ins.append(I('info', f'Writes {hot[0][1]}, which {hot[0][0]} other processes read',
            'A data contract hotspot: a bad value or a field change here breaks every process that reads it downstream.'))
    if st and len(auto) / len(st) >= .4:
        ins.append(I('good', f'{len(auto)} of {len(st)} steps run without a person', 'Already well automated; focus effort elsewhere.'))
    if bp['provenance'] != 'docs' or bp['confidence'] in ('low', ''):
        ins.append(I('caution', {'pattern': 'Steps are the standard BP pattern, not documented', 'inferred': 'Steps are partly inferred'}.get(bp['provenance'], 'Steps come from Workday docs'),
            'Doc-based approval chains are often different in a real tenant. Verify the definition in your tenant before relying on this lane view.'))
    return m, ins
for bp in bps.values():
    bp['metrics'], bp['insights'] = bp_insights(bp)
    bp['score'] = bp['metrics']['handoffs'] * 2 + bp['metrics']['offline'] * 3 + bp['metrics']['approvals'] + (2 if not bp['metrics']['write_apis'] else 0)

# ---------------------------------------------------------------- L1 / L2 roll-ups
l2s = {}
for (area, sub), (l1, name, order) in L2MAP.items():
    i = l2_id(l1, name)
    l2s.setdefault(i, dict(id=i, l1=l1, name=name, order=order, subareas=[], bps=[]))['subareas'].append(f'{area}: {sub}')
for bp in bps.values():
    if bp['l2'] not in l2s:
        l2s[bp['l2']] = dict(id=bp['l2'], l1=bp['l1'], name=bp['l2'].split('.', 1)[1].replace('_', ' ').capitalize(), order=99, subareas=[], bps=[])
    l2s[bp['l2']]['bps'].append(bp['id'])
def rollup(ids):
    b = [bps[x] for x in ids]
    m = Counter()
    for x in b: m.update(x['metrics'])
    depts = Counter(s['dept'] for x in b for s in x['steps'] if not s['auto'])
    return dict(bps=len(b), **{k: m[k] for k in ('steps', 'human', 'auto', 'approvals', 'offline', 'handoffs')},
                no_write_api=sum(1 for x in b if not x['metrics']['write_apis']), depts=dict(sorted(depts.items())))
def group_insights(ids, label):
    b = [bps[x] for x in ids]; r = rollup(ids); ins = []
    if not b: return r, ins
    top = sorted(b, key=lambda x: (-x['score'], x['name']))[:3]
    if top[0]['score'] > 0:
        ins.append(I('risk', 'Friction hotspots: ' + ', '.join(x['name'] for x in top),
            'Ranked by hand-offs, manual to-dos, approval layers and missing write APIs. Start process improvement here.'))
    if r['steps']:
        pct = round(100 * r['auto'] / r['steps'])
        ins.append(I('good' if pct >= 40 else 'info', f'{pct}% of steps are automated',
            f'{r["human"]} of {r["steps"]} steps need a person. The rest are service steps, integrations or notifications.'))
    if r['offline']:
        ins.append(I('risk', f'{r["offline"]} manual to-do steps', 'Work done outside the system with only a tick as evidence.'))
    if r['no_write_api']:
        ins.append(I('info', f'{r["no_write_api"]} of {r["bps"]} processes have no write API',
            'These can only be started by a person in the UI, which limits automation and system replacement.'))
    top_d = sorted(r['depts'].items(), key=lambda kv: -kv[1])[:4]
    if len(r['depts']) >= 3:
        ins.append(I('info', f'{len(r["depts"])} departments do the human work',
            'Mostly ' + ', '.join(f'{DEPT_LABEL.get(d, d)} ({n})' for d, n in top_d) + '. Cross-department chains need an owner who sees the whole flow, not just their step.'))
    return r, ins
for x in l2s.values():
    x['bps'] = sorted(x['bps'], key=lambda i: bps[i]['name'])
    x['metrics'], x['insights'] = group_insights(x['bps'], x['name'])
l1s = []
for x in L1:
    ids = [b for l2 in l2s.values() if l2['l1'] == x['id'] for b in l2['bps']]
    m, ins = group_insights(ids, x['name'])
    l2ids = sorted((l2['id'] for l2 in l2s.values() if l2['l1'] == x['id'] and l2['bps']), key=lambda i: (l2s[i]['order'], i))
    l1s.append(dict(x, l2=l2ids, metrics=m, insights=ins))
l2s = {k: v for k, v in l2s.items() if v['bps']}

# aggregated hand-offs between L2 groups (architecture map) and between L1 chains
agg = defaultdict(lambda: dict(n=0, kinds=Counter(), via=Counter(), pairs=[]))
for e in edges:
    a, b = bps[e['s']]['l2'], bps[e['t']]['l2']
    if a == b: continue
    g = agg[(a, b)]; g['n'] += 1; g['kinds'][e['kind']] += 1; g['via'].update(e['via'])
    if len(g['pairs']) < 6: g['pairs'].append([e['s'], e['t']])
l2_edges = [dict(s=a, t=b, n=g['n'], kinds=dict(sorted(g['kinds'].items())), via=[t for t, _ in g['via'].most_common(5)], pairs=g['pairs'])
            for (a, b), g in sorted(agg.items())]
cross = Counter()
for e in l2_edges:
    a, b = l2s[e['s']]['l1'], l2s[e['t']]['l1']
    if a != b: cross[(a, b)] += e['n']
arch_insights = []
for (a, b), n in cross.most_common(4):
    na = next(x['name'] for x in l1s if x['id'] == a); nb = next(x['name'] for x in l1s if x['id'] == b)
    vias = Counter(t for e in l2_edges if l2s[e['s']]['l1'] == a and l2s[e['t']]['l1'] == b for t in e['via'])
    arch_insights.append(I('info', f'{na} hands {n} links to {nb}',
        f'Mostly through {", ".join(t for t, _ in vias.most_common(3)) or "process triggers"}. These seams cross department lines, so they need a named owner and a reconciliation check.'))
hub = sorted(bps.values(), key=lambda x: (-(in_deg[x['id']] + out_deg[x['id']]), x['name']))[:3]
arch_insights.insert(0, I('risk', 'Most connected processes: ' + ', '.join(x['name'] for x in hub),
    'These sit on the most hand-offs. A change, outage or delay here ripples into the most other processes.'))

model = dict(
    version=1,
    standard=dict(levels=[
        dict(level='L1', name='Value chain', what='End-to-end capability (APQC PCF category style), for example Hire to Retire.'),
        dict(level='L2', name='Process group', what='A family of related processes inside the chain, for example Attract and recruit.'),
        dict(level='L3', name='Business process', what='A Workday business process type, for example Hire.'),
        dict(level='L4', name='Process flow', what='Steps as a BPMN 2.0 swimlane: lanes are security groups shown as personas, grouped by department.'),
        dict(level='L5', name='Task', what='One step: who does it, the work instruction, the data and fields touched, APIs and the control it provides.'),
    ], notation='BPMN 2.0 (start and end events; user, manual, service and send tasks; call activities for sub-processes; one lane per persona)'),
    departments=[dict(id=d, label=DEPT_LABEL.get(d, d)) for d in DEPT_ORDER],
    l1=l1s, l2=[l2s[k] for k in sorted(l2s)], bps=[bps[k] for k in sorted(bps)],
    edges=edges, l2_edges=l2_edges, arch_insights=arch_insights, master_data=MASTER,
    fields={k: fields[k] for k in sorted(fields)}, table_area={k: tarea.get(k, '') for k in sorted(used_tables)},
)
with open(f'{out}/process_model.json', 'w') as f:
    json.dump(model, f, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
print(f'process_model.json: {len(l1s)} L1, {len(l2s)} L2, {len(bps)} BPs, {sum(len(b["steps"]) for b in bps.values())} steps, {len(edges)} hand-offs ({sum(1 for e in edges if e["kind"] != "data")} flow), {len(l2_edges)} L2 links')
