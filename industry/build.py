"""IND-001: industry FDM frameworks. Source of industry/frameworks.json (public, our own words).

Each industry answers the same eight finance decisions, names the signature ledger accounts, worktags,
books and ledgers that a Financial Data Model built for it would carry, and lists recipe cards (repeatable
event-to-journal patterns) and six accelerators. industry/score.py rates a tenant FDM profile against all of them.

Run: python3 industry/build.py           (writes industry/frameworks.json)
     python3 industry/build.py --check   (fails if frameworks.json is stale; used by tests)

Matching rules (used by score.py):
  account  'match' is a list of regexes tried against lower-cased ledger account names
  worktag  'types' are Workday accounting worktag type ids; a type counts only when the tenant has values for it.
           'match' regexes are tried against the names of custom worktags and custom organizations
  book     'match' regexes are tried against book code names (and 'ledger' entries against ledger type names)
  signal   'kind' is journal_source | spend_category | revenue_category | posting_rule | sales_item | book_code, plus 'match'.
           journal_source signals look only at sources the customer created, because delivered sources exist in every tenant
Every item carries 'd', the decision (D1..D8) it evidences, so the scorer can grade each decision too.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'frameworks.json')

DECISIONS = [
    {'id': 'D1', 'name': 'Posting grain', 'question': 'What level of detail reaches the ledger, and what stays in the source system?'},
    {'id': 'D2', 'name': 'Accounting route', 'question': 'Are journals built in the source system, by a rules engine on imported events, or by native Workday transactions?'},
    {'id': 'D3', 'name': 'Books and basis', 'question': 'Which sets of balances must exist side by side (local GAAP, IFRS, statutory, regulatory, tax, management)?'},
    {'id': 'D4', 'name': 'Dimensions', 'question': 'Which worktags are mandatory, who owns their values, and which accounts require them?'},
    {'id': 'D5', 'name': 'Measurement feeds', 'question': 'Who produces and signs off estimates, valuations and true-ups before they post?'},
    {'id': 'D6', 'name': 'Cash and settlement', 'question': 'Who instructs payments, who collects, and how is cash matched back to the ledger?'},
    {'id': 'D7', 'name': 'Control and lineage', 'question': 'How do we prove every balance back to its source and replay a period on demand?'},
    {'id': 'D8', 'name': 'Close, security and FX', 'question': 'Who owns each entity and book at close, who may see what, and how are currencies translated?'},
]

ACCELERATOR_KINDS = {'build': 'Configure and build', 'operate': 'Operate and assure'}


def A(name, d, *match):
    return {'name': name, 'd': d, 'match': list(match)}


def W(name, d, examples, types=(), match=()):
    return {'name': name, 'd': d, 'examples': examples, 'types': list(types), 'match': list(match)}


def B(name, d, *match, ledger=False):
    return {'name': name, 'd': d, 'match': list(match), 'ledger': ledger}


def S(name, d, kind, *match):
    return {'name': name, 'd': d, 'kind': kind, 'match': list(match)}


def R(rid, title, d, flow=''):
    return {'id': rid, 'title': title, 'd': d, 'flow': flow}


def accel(coa, rules, feeds, books, mi, close):
    return [
        {'n': 1, 'kind': 'build', 'title': 'Chart of accounts and worktag model', 'text': coa},
        {'n': 2, 'kind': 'build', 'title': 'Posting rule library', 'text': rules},
        {'n': 3, 'kind': 'build', 'title': 'Source data connectors', 'text': feeds},
        {'n': 4, 'kind': 'build', 'title': 'Multi-book and basis pack', 'text': books},
        {'n': 5, 'kind': 'operate', 'title': 'Management information', 'text': mi},
        {'n': 6, 'kind': 'operate', 'title': 'Close, controls and reconciliation', 'text': close},
    ]


# ---- shared building blocks -------------------------------------------------------------------------------
CORE_WORKTAGS = [
    W('Company', 'D8', 'Legal entities', ['COMPANY']),
    W('Cost center', 'D4', 'Finance, Operations, Sales', ['COST_CENTER']),
    W('Intercompany affiliate', 'D8', 'The other company on an intercompany line', ['INTERCOMPANY_AFFILIATE'], [r'intercompany']),
    W('Ledger account hierarchy', 'D4', 'Summaries for reporting', ['LEDGER_ACCOUNT_SUMMARY']),
]

GENERIC = {
    'id': 'generic', 'name': 'Generic commercial', 'group': 'Baseline',
    'summary': 'The baseline every Financial Data Model needs, whatever the industry: one chart of accounts, a small set of governed worktags, primary and adjustment books, and native Workday transactions as the main source of journals.',
    'fits': 'Use it when no industry framework scores clearly higher, or as the floor that an industry framework adds to.',
    'decisions': {
        'D1': 'Transaction level for native Workday activity (supplier invoices, customer invoices, expenses, payroll). Summarised journals only for the few external feeds.',
        'D2': 'Native Workday business processes with account posting rules. Imported journals are the exception and come in through one journal source per feed.',
        'D3': 'One primary book, with adjustment book codes for local GAAP, IFRS and tax where the group reports them.',
        'D4': 'Company, cost center, region or location, project, spend category and revenue category. Each one has a named owner and a value request process.',
        'D5': 'Accruals, depreciation and allocations run inside Workday. Few or no external estimates.',
        'D6': 'Workday settlement runs for suppliers and expense payees, and bank statement reconciliation for cash.',
        'D7': 'Journal lines drill back to the business process that created them. Reconciliations live beside the account they prove.',
        'D8': 'Company is the security and close boundary. One fiscal schedule. Translation and revaluation at period end.',
    },
    'accounts': [
        A('Cash and bank', 'D6', r'\bcash\b', r'bank'),
        A('Trade receivables', 'D6', r'receivable.*trade|trade.*receivable|accounts receivable'),
        A('Allowance for doubtful accounts', 'D5', r'allowance|doubtful|expected credit'),
        A('Prepaid expenses', 'D5', r'prepaid'),
        A('Property, plant and equipment', 'D5', r'equipment|buildings|fixed asset|capital asset|property'),
        A('Accumulated depreciation', 'D5', r'accumulated depreciation'),
        A('Accounts payable', 'D6', r'accounts payable'),
        A('Accrued liabilities', 'D5', r'accrued'),
        A('Payroll liabilities', 'D6', r'salar|wages|payroll'),
        A('Taxes payable', 'D8', r'tax(es)? payable|vat payable|sales tax'),
        A('Deferred revenue', 'D5', r'deferred revenue|unearned revenue|contract liabilit'),
        A('Intercompany receivable and payable', 'D8', r'intercompany (receivable|payable)|due (to|from)'),
        A('Retained earnings', 'D8', r'retained earnings'),
        A('Revenue', 'D1', r'^(revenue|sales)\b|(?<!deferred )(?<!unearned )(?<!prepaid )revenue$'),
        A('Cost of sales', 'D1', r'cost of (sales|goods|revenue)'),
        A('Depreciation expense', 'D5', r'^depreciation'),
        A('Foreign exchange gain or loss', 'D8', r'exchange (gain|loss)|fx (gain|loss)'),
        A('Translation reserve', 'D8', r'translation|cta'),
        A('Right-of-use asset and lease liability', 'D3', r'right.of.use|rou|lease liabilit'),
    ],
    'worktags': CORE_WORKTAGS + [
        W('Region or location', 'D4', 'Geographic reporting', ['REGION', 'LOCATION']),
        W('Project', 'D4', 'Internal and capital projects', ['PROJECT']),
        W('Spend category', 'D1', 'What was bought', ['SPEND_CATEGORY']),
        W('Revenue category', 'D1', 'What was sold', ['REVENUE_CATEGORY']),
    ],
    'books': [
        B('Primary or common book', 'D3', r'common|primary|accrual basis'),
        B('Local GAAP adjustments', 'D3', r'local gaap'),
        B('IFRS adjustments', 'D3', r'ifrs'),
        B('Tax adjustments', 'D3', r'tax (book|adjust)'),
        B('Management adjustments', 'D3', r'management'),
        B('Actuals ledger', 'D7', r'actuals', ledger=True),
    ],
    'signals': [
        S('Manual journal source', 'D2', 'journal_source', r'manual'),
        S('Payables posting rule', 'D6', 'posting_rule', r'^payables$'),
        S('Receivables posting rule', 'D6', 'posting_rule', r'^receivables$'),
        S('Realised and unrealised FX rules', 'D8', 'posting_rule', r'currency (gain|loss)'),
        S('Translation rules', 'D8', 'posting_rule', r'translation'),
    ],
    'recipes': [
        R('RC-01', 'Supplier invoice to payment', 'D6', 'Supplier invoice, match, approve, settle, reconcile bank'),
        R('RC-02', 'Customer invoice to cash', 'D6', 'Invoice, receipt, application, write-off'),
        R('RC-03', 'Expense report to reimbursement', 'D6', 'Expense report, approval, payment, card reconciliation'),
        R('RC-04', 'Payroll results to ledger', 'D1', 'Pay run, payroll accounting, accrual and reversal'),
        R('RC-05', 'Asset acquisition and depreciation', 'D5', 'Capitalise, depreciate, dispose'),
        R('RC-06', 'Accruals and prepaid amortisation', 'D5', 'Receipt accrual, prepaid schedule, reversal'),
        R('RC-07', 'Intercompany charge and settlement', 'D8', 'Intercompany invoice or journal, elimination, settlement'),
        R('RC-08', 'Month-end revaluation, translation and consolidation', 'D8', 'Revalue, translate, eliminate, report'),
    ],
    'accelerators': accel(
        'A four-digit chart grouped by statement line, with summaries that allow an account in more than one rollup, and a short worktag list with an owner each.',
        'Default account posting rules per event type, with spend and revenue categories as the conditions that choose the account.',
        'One journal source and one integration per outside system (bank, payroll provider, billing), each with a control total.',
        'Primary book plus adjustment book codes for each reporting basis the group files.',
        'Standard P&L, balance sheet and cash reports by company, cost center and region.',
        'Close checklist, account reconciliation templates and period locks per company.'),
    'sub_sectors': [],
}

INSURANCE_CORE = {
    'accounts': [
        A('Premiums receivable', 'D6', r'premium(s)? receivable'),
        A('Unearned premium reserve', 'D5', r'unearned premium'),
        A('Outstanding claims reserve', 'D5', r'(claims?|loss) reserve|outstanding claims|case reserve'),
        A('Incurred but not reported reserve', 'D5', r'ibnr|incurred but not reported'),
        A('Reinsurance recoverable', 'D6', r'reinsurance recoverable|recoverable.*reinsur'),
        A('Deferred acquisition cost', 'D5', r'deferred acquisition|\bdac\b'),
        A('Commission payable', 'D6', r'commission(s)? payable'),
        A('Ceded premium payable', 'D6', r'ceded premium|reinsurance payable'),
        A('Earned premium', 'D1', r'earned premium|premium(s)? earned|premium income'),
        A('Claims incurred', 'D1', r'claims? (incurred|expense|paid)|losses incurred'),
        A('Claims handling expense', 'D1', r'claims? handling|loss adjustment|\blae\b'),
        A('Investment income', 'D6', r'investment income'),
        A('Insurance contract liabilities (IFRS 17)', 'D3', r'contractual service margin|\bcsm\b|liability for (remaining|incurred)|risk adjustment'),
    ],
    'worktags': [
        W('Line of business', 'D4', 'Motor, Property, Liability', ['LINE_OF_BUSINESS'], [r'line of business|\blob\b|class of business']),
        W('Product', 'D4', 'Policy product or plan', [], [r'product']),
        W('Underwriting or accident year', 'D4', '2024, 2025, 2026', [], [r'underwriting year|accident year|policy year']),
        W('Cohort (IFRS 17 group of contracts)', 'D3', 'Annual cohort, profitability bucket', [], [r'cohort|group of contracts|portfolio']),
        W('Treaty', 'D4', 'Quota share, excess of loss', [], [r'treaty']),
        W('Distribution channel', 'D4', 'Direct, broker, MGA', [], [r'channel|distribution']),
    ],
    'books': [
        B('IFRS 17 book', 'D3', r'ifrs ?17|ifrs'),
        B('Statutory book', 'D3', r'statutory|\bstat\b|solvency'),
        B('Local GAAP or US GAAP (LDTI) book', 'D3', r'gaap|ldti'),
        B('Tax book', 'D3', r'tax (book|adjust)'),
        B('Management book', 'D3', r'management'),
    ],
    'signals': [
        S('Journal source for policy, billing or claims events', 'D2', 'journal_source', r'policy|premium|claim|billing system|accounting center'),
        S('Journal source for actuarial reserves', 'D5', 'journal_source', r'actuar|reserve|ibnr'),
    ],
}

INSURANCE = {
    'id': 'insurance', 'name': 'Insurance', 'group': 'Financial services',
    'summary': 'Policy, billing, claims and actuarial systems stay the record of the contract; Finance receives governed events, applies rules and holds several bases of the same balances.',
    'fits': 'Carriers, health insurers, life insurers, reinsurers and intermediaries.',
    'decisions': {
        'D1': 'Policy and claim detail stays in the source systems and a detailed event store; the ledger gets one line per event type, line of business, product and cohort.',
        'D2': 'An accounting rules engine (Workday Accounting Center or equivalent) turns approved policy, billing and claims events into journals, with finance owning the rules.',
        'D3': 'IFRS 17 or US GAAP alongside statutory or Solvency II, tax and management books, all from one event set.',
        'D4': 'Line of business, product, underwriting or accident year, cohort, treaty and channel are governed worktags, required on the premium and claims accounts.',
        'D5': 'Actuarial teams certify reserves, IBNR and IFRS 17 measurement before they post; Finance posts the movements, not the models.',
        'D6': 'Billing collects premium, claims systems pay claims, and premium, claims and commission control accounts reconcile back to the source totals.',
        'D7': 'Every journal carries the source batch and event ids, so a period can be rebuilt from the event store and tied out to the source.',
        'D8': 'Legal entity and fund ownership decide security; multi-currency treaties need FX at transaction and translation at close.',
    },
    **INSURANCE_CORE,
    'recipes': [
        R('RC-01', 'Written premium, receivable and unearned premium', 'D2', 'Policy and billing events, rules engine, premium control account, reconcile to billing totals'),
        R('RC-02', 'Earned premium and acquisition cost amortisation', 'D5'),
        R('RC-03', 'Case reserve and claim reopen movements', 'D5'),
        R('RC-04', 'IBNR and claims handling true-up', 'D5'),
        R('RC-05', 'Claim payment, recovery, salvage and subrogation', 'D6'),
        R('RC-06', 'Ceded premium, recoverables and settlement', 'D6'),
        R('RC-07', 'Investment income, cash and ledger reconciliation', 'D6'),
        R('RC-08', 'Multi-basis close and reporting', 'D3'),
    ],
    'accelerators': accel(
        'Insurance chart and worktag spine for entity, line of business, product, cohort, treaty and channel.',
        'Rules for premium spread, acquisition cost, claims, IBNR, commission and cash, owned by Finance.',
        'Templated pipelines for policy, claims, actuarial, treaty and commission data into a detailed event store.',
        'Book code design for IFRS 17, statutory, Solvency II and management reporting.',
        'Combined ratio, loss ratio, gross-to-net and contractual service margin views.',
        'Close checklist, source-to-ledger reconciliations and control evidence that an agent can run.'),
    'sub_sectors': [
        {'id': 'pc', 'name': 'P&C carrier',
         'summary': 'Short-tail and long-tail property and casualty with annual statement lines, catastrophe events and heavy reinsurance.',
         'accounts': [A('Salvage and subrogation recoverable', 'D6', r'salvage|subrogation'), A('Catastrophe reserve', 'D5', r'catastrophe')],
         'worktags': [W('Annual statement line', 'D4', 'Commercial auto, workers comp', [], [r'statement line']),
                      W('Jurisdiction or state', 'D8', 'NY, TX, CA', [], [r'\bstates?\b|jurisdiction']),
                      W('Loss adjustment expense type', 'D5', 'Defence and cost containment, adjusting and other', [], [r'lae|dcc|adjusting']),
                      W('Reinsurer status', 'D6', 'Authorised, unauthorised, certified', [], [r'reinsurer'])],
         'recipes': [R('RC-09', 'Catastrophe rapid estimate and development', 'D5'), R('RC-10', 'Delegated authority bordereaux', 'D2'), R('RC-11', 'Combined-ratio close', 'D8')]},
        {'id': 'life', 'name': 'Life insurer',
         'summary': 'Long-duration contracts with benefit reserves, unit-linked or separate account assets and policy loans.',
         'accounts': [A('Policy benefit reserves', 'D5', r'benefit reserve|policy reserve|future policy benefit'),
                      A('Separate account assets and liabilities', 'D3', r'separate account|unit.linked'),
                      A('Policy loans', 'D6', r'policy loan'),
                      A('Market risk benefits', 'D5', r'market risk benefit')],
         'worktags': [W('Plan or product code', 'D4', 'Term, whole life, annuity', [], [r'plan code|product']),
                      W('Issue-year cohort', 'D3', '2019 cohort', [], [r'issue year|cohort']),
                      W('Fund', 'D4', 'Unit-linked fund', ['FUND'])],
         'recipes': [R('RC-09', 'Benefit reserve unlock and assumption update', 'D5'), R('RC-10', 'Separate account sweep', 'D6')]},
        {'id': 'health', 'name': 'Health insurer',
         'summary': 'Short-duration medical cover with high claim volumes, provider settlements and regulated loss ratios.',
         'accounts': [A('Medical claims payable', 'D5', r'medical claims|claims payable'),
                      A('Premium deficiency reserve', 'D5', r'premium deficiency'),
                      A('Loss ratio rebate payable', 'D5', r'rebate payable|\bmlr\b|medical loss ratio'),
                      A('Risk adjustment receivable or payable', 'D5', r'risk adjustment'),
                      A('Capitation payable', 'D6', r'capitation')],
         'worktags': [W('Member segment', 'D4', 'Commercial, Medicare, Medicaid', [], [r'member|segment|medicare|medicaid']),
                      W('Provider network', 'D4', 'In network, out of network', [], [r'provider|network']),
                      W('Service category', 'D1', 'Inpatient, outpatient, pharmacy', [], [r'service category|pharmacy'])],
         'recipes': [R('RC-09', 'Claims lag triangle and IBNR', 'D5'), R('RC-10', 'Loss ratio rebate accrual', 'D5'), R('RC-11', 'Capitation and provider settlement', 'D6')]},
        {'id': 'broker', 'name': 'Broker and MGA',
         'summary': 'Intermediaries earning commission and fees while holding client and insurer money in trust.',
         'accounts': [A('Fiduciary or client money cash', 'D6', r'fiduciary|client money|trust (account|cash)|premium trust'),
                      A('Premium payable to insurers', 'D6', r'(due|payable) to (insurer|carrier)|insurer payable'),
                      A('Commission revenue', 'D1', r'commission (revenue|income)|brokerage'),
                      A('Contingent or profit commission receivable', 'D5', r'contingent commission|profit commission')],
         'worktags': [W('Carrier or market', 'D4', 'Insurer placed with', [], [r'carrier|market|insurer']),
                      W('Binding authority', 'D2', 'Delegated authority contract', [], [r'binder|binding']),
                      W('Producer', 'D4', 'Producing broker', [], [r'producer'])],
         'recipes': [R('RC-09', 'Bordereaux to insurer settlement', 'D6'), R('RC-10', 'Client money reconciliation', 'D7'), R('RC-11', 'Commission split and producer pay', 'D6')]},
        {'id': 'reinsurer', 'name': 'Reinsurer',
         'summary': 'Assumed business from cedants, retrocession out, and balances settled by treaty statements.',
         'accounts': [A('Assumed premium', 'D1', r'assumed premium|premium assumed'),
                      A('Retrocession ceded', 'D6', r'retrocession|retro'),
                      A('Funds withheld', 'D6', r'funds withheld'),
                      A('Reinsurance balances receivable', 'D6', r'reinsurance balance')],
         'worktags': [W('Treaty or contract', 'D4', 'Treaty id', [], [r'treaty|contract']),
                      W('Cedant', 'D4', 'Ceding company', [], [r'cedant']),
                      W('Layer and peril', 'D4', 'Cat XL layer 2, windstorm', [], [r'layer|peril'])],
         'recipes': [R('RC-09', 'Treaty statement to technical account', 'D2'), R('RC-10', 'Retrocession cession and recovery', 'D6')]},
    ],
}

BANKING = {
    'id': 'banking', 'name': 'Banking and capital markets', 'group': 'Financial services',
    'summary': 'Core banking, lending and trading systems hold the contracts; Finance needs product-level net interest income, expected credit loss and regulatory views.',
    'fits': 'Retail and commercial banks, lenders and asset or wealth managers.',
    'decisions': {
        'D1': 'Balances and accruals by product, portfolio and customer segment; account and trade detail stay in core systems.',
        'D2': 'Subledger events from core banking and trading pass through a rules engine; native Workday covers overheads only.',
        'D3': 'IFRS or US GAAP, local GAAP and a regulatory reporting basis, plus a management view with funds transfer pricing.',
        'D4': 'Product, portfolio, customer segment, branch, counterparty and credit stage are governed and required on loan and deposit accounts.',
        'D5': 'Risk teams certify expected credit loss and fair values; treasury certifies transfer pricing rates.',
        'D6': 'Payments and settlement run in banking systems; nostro and suspense accounts reconcile daily.',
        'D7': 'Daily balance tie-out from subledger to ledger with full lineage for regulators.',
        'D8': 'Legal entity and branch security, daily FX revaluation, strict period control.',
    },
    'accounts': [
        A('Loans and advances to customers', 'D1', r'loans? (and advances|receivable)|advances to customers'),
        A('Expected credit loss allowance', 'D5', r'expected credit loss|\becl\b|loan loss'),
        A('Customer deposits', 'D1', r'deposits from customers|customer deposits'),
        A('Interest income', 'D1', r'interest income'),
        A('Interest expense', 'D1', r'interest expense'),
        A('Fee and commission income', 'D1', r'fee (and|&) commission|fee income'),
        A('Trading assets and derivatives', 'D5', r'trading|derivative'),
        A('Hedge reserve', 'D3', r'hedg'),
        A('Nostro and vostro accounts', 'D7', r'nostro|vostro'),
    ],
    'worktags': [
        W('Product', 'D4', 'Mortgage, card, current account', [], [r'product']),
        W('Portfolio or book', 'D4', 'Banking book, trading book', [], [r'portfolio|book']),
        W('Customer segment', 'D4', 'Retail, SME, corporate', [], [r'segment']),
        W('Branch', 'D8', 'Branch or booking office', [], [r'branch']),
        W('Credit stage', 'D5', 'Stage 1, 2, 3', [], [r'stage']),
        W('Counterparty', 'D4', 'Counterparty id', ['CUSTOMER'], [r'counterparty']),
    ],
    'books': [B('IFRS or US GAAP book', 'D3', r'ifrs|gaap'), B('Regulatory reporting book', 'D3', r'regulat|basel|prudential'), B('Management and FTP book', 'D3', r'management|ftp|transfer pric'), B('Tax book', 'D3', r'tax (book|adjust)')],
    'signals': [S('Journal source for core banking events', 'D2', 'journal_source', r'core banking|loan|deposit|trade|accounting center')],
    'recipes': [R('RC-01', 'Loan origination and drawdown', 'D2'), R('RC-02', 'Daily interest accrual', 'D1'), R('RC-03', 'Expected credit loss movement', 'D5'), R('RC-04', 'Fee and commission recognition', 'D1'), R('RC-05', 'Fair value and hedge accounting', 'D5'), R('RC-06', 'Funds transfer pricing charge', 'D3'), R('RC-07', 'Nostro and suspense reconciliation', 'D7'), R('RC-08', 'Regulatory close', 'D8')],
    'accelerators': accel('Banking chart with product, portfolio, segment and stage worktags.', 'Rules for accruals, credit loss, fees and transfer pricing.', 'Connectors for core banking, lending and trading balances.', 'Books for IFRS 9, local GAAP and regulatory bases.', 'Net interest margin, cost of risk and cost-to-income views.', 'Daily subledger-to-ledger tie-out and suspense ageing.'),
    'sub_sectors': [
        {'id': 'bank', 'name': 'Retail and commercial bank', 'summary': 'Deposit-funded lending through branches and digital channels.',
         'accounts': [A('Mortgage loans', 'D1', r'mortgage'), A('Card receivables', 'D1', r'card receivable')], 'worktags': [W('Channel', 'D4', 'Branch, digital', [], [r'channel'])], 'recipes': [R('RC-09', 'Card interchange and rewards', 'D1')]},
        {'id': 'asset_mgmt', 'name': 'Asset and wealth manager', 'summary': 'Fee income from funds and mandates; seed capital and carried interest.',
         'accounts': [A('Management fee revenue', 'D1', r'management fee'), A('Performance fee or carried interest', 'D5', r'performance fee|carried interest'), A('Seed investments', 'D5', r'seed')],
         'worktags': [W('Fund or mandate', 'D4', 'Fund id', ['FUND'], [r'fund|mandate']), W('Share class', 'D4', 'Class A', [], [r'share class'])], 'recipes': [R('RC-09', 'Fee accrual from assets under management', 'D1')]},
    ],
}

HEALTHCARE = {
    'id': 'healthcare', 'name': 'Healthcare providers', 'group': 'Healthcare',
    'summary': 'Patient accounting systems hold encounters and charges; Finance tracks net patient revenue by payer and service line, plus third-party settlements.',
    'fits': 'Hospitals, health systems and physician groups.',
    'decisions': {
        'D1': 'Summarised by facility, service line and payer; patient and encounter detail stay in the patient accounting system.',
        'D2': 'Daily revenue and cash journals imported from patient accounting; supply chain, payroll and overheads native in Workday.',
        'D3': 'GAAP book, cost report or regulatory view, and a not-for-profit fund view where relevant.',
        'D4': 'Facility, department, service line, payer or financial class and provider are governed worktags.',
        'D5': 'Revenue cycle teams certify contractual allowances and bad debt; reimbursement teams certify settlement estimates.',
        'D6': 'Payer remittances post in patient accounting; Finance reconciles deposits to bank and remits.',
        'D7': 'Daily patient-accounting-to-ledger tie-out by facility.',
        'D8': 'Facility-level security, mostly single currency.',
    },
    'accounts': [
        A('Patient accounts receivable', 'D6', r'patient (accounts )?receivable'),
        A('Contractual allowances', 'D5', r'contractual allowance'),
        A('Third-party settlements', 'D5', r'third.party settlement|cost report|medicare|medicaid'),
        A('Net patient service revenue', 'D1', r'patient (service )?revenue'),
        A('Charity care', 'D5', r'charity care'),
        A('Malpractice or self-insurance reserve', 'D5', r'malpractice|professional liability|self.insur'),
        A('Medical supplies inventory', 'D1', r'medical suppl|pharmacy inventory'),
    ],
    'worktags': [
        W('Payer or financial class', 'D4', 'Medicare, commercial, self-pay', [], [r'payer|payor|financial class']),
        W('Service line', 'D4', 'Cardiology, oncology', [], [r'service line']),
        W('Facility or location', 'D8', 'Hospital, clinic', ['LOCATION'], [r'facility|hospital|clinic']),
        W('Department or unit', 'D4', 'Nursing unit', ['COST_CENTER']),
        W('Provider', 'D4', 'Physician group', [], [r'provider|physician']),
    ],
    'books': [B('GAAP book', 'D3', r'gaap|common|accrual basis'), B('Cost report or regulatory book', 'D3', r'cost report|regulat'), B('Tax book', 'D3', r'tax (book|adjust)')],
    'signals': [S('Journal source for patient accounting', 'D2', 'journal_source', r'patient|revenue cycle|charge'), S('Medical spend categories', 'D1', 'spend_category', r'medical|surgical|pharma|implant')],
    'recipes': [R('RC-01', 'Daily charges and net revenue from patient accounting', 'D2'), R('RC-02', 'Contractual allowance and bad debt true-up', 'D5'), R('RC-03', 'Payer remittance and cash posting', 'D6'), R('RC-04', 'Third-party settlement estimate', 'D5'), R('RC-05', 'Supply chain par level and consumption', 'D1'), R('RC-06', 'Physician compensation accrual', 'D5'), R('RC-07', 'Cost report allocation', 'D3'), R('RC-08', 'Facility close', 'D8')],
    'accelerators': accel('Provider chart with payer, service line, facility and provider worktags.', 'Rules for net revenue, allowances and settlements.', 'Connectors for patient accounting and supply chain systems.', 'Books for GAAP and cost report bases.', 'Net revenue per adjusted discharge, days in AR and labour cost per unit views.', 'Daily revenue tie-out and settlement reserve reviews.'),
    'sub_sectors': [],
}

HIGHER_ED = {
    'id': 'higher_ed', 'name': 'Higher education', 'group': 'Public and not-for-profit',
    'summary': 'Universities run fund accounting with grants, gifts, endowments and student charges, and control spending against budgets with encumbrances.',
    'fits': 'Universities, colleges and research institutions.',
    'decisions': {
        'D1': 'Transaction level, because sponsored research and restricted gifts need line-level cost evidence.',
        'D2': 'Native Workday for grants, gifts, endowment and student charges; few imported feeds.',
        'D3': 'One GAAP or GASB book; donor restriction or net asset class carried as a worktag.',
        'D4': 'Fund, grant, gift, program, academic unit and function are governed; awards drive required combinations.',
        'D5': 'Sponsored research teams certify facilities and administration rates and effort; investment office certifies endowment values.',
        'D6': 'Student receivables and financial aid disbursements settle through Workday; sponsor billing and drawdowns from awards.',
        'D7': 'Award-level audit trail for sponsor audits.',
        'D8': 'Budget checks with commitment and obligation ledgers; mostly single currency.',
    },
    'accounts': [
        A('Tuition and fees receivable', 'D6', r'tuition|student (accounts )?receivable'),
        A('Scholarship allowance', 'D5', r'scholarship|financial aid'),
        A('Grants and contracts receivable', 'D6', r'grants? (and contracts )?receivable|sponsor'),
        A('Endowment investments', 'D5', r'endowment'),
        A('Net assets with donor restrictions', 'D3', r'donor restriction|restricted net assets'),
        A('Deferred tuition revenue', 'D5', r'deferred tuition'),
        A('Indirect cost recovery', 'D5', r'indirect cost|facilities and administration|f&a'),
    ],
    'worktags': [
        W('Fund', 'D4', 'Operating, restricted, endowment', ['FUND']),
        W('Grant', 'D4', 'Sponsored award', ['GRANT']),
        W('Gift', 'D4', 'Donor gift', ['GIFT']),
        W('Program', 'D4', 'Instruction, research', ['PROGRAM']),
        W('Academic unit', 'D8', 'School or department', ['ACADEMIC_UNIT']),
        W('Investment pool', 'D5', 'Endowment pool', ['INVESTMENT_POOL'], [r'investment pool']),
    ],
    'books': [B('GAAP or GASB book', 'D3', r'gaap|accrual basis|common'), B('Commitment ledger', 'D8', r'commitment', ledger=True), B('Obligation ledger', 'D8', r'obligation', ledger=True)],
    'signals': [S('Tuition, grant or gift revenue categories', 'D1', 'revenue_category', r'tuition|grant|gift|sponsor'), S('Student or research journal source', 'D2', 'journal_source', r'student|research|sponsor')],
    'recipes': [R('RC-01', 'Sponsored award setup to billing', 'D6'), R('RC-02', 'Facilities and administration cost recovery', 'D5'), R('RC-03', 'Gift receipt and restriction release', 'D3'), R('RC-04', 'Endowment payout and unitisation', 'D5'), R('RC-05', 'Student charge to financial aid to cash', 'D6'), R('RC-06', 'Encumbrance roll forward at year end', 'D8'), R('RC-07', 'Effort certification and cost transfer', 'D7'), R('RC-08', 'Net asset class reporting', 'D3')],
    'accelerators': accel('Fund accounting chart with fund, grant, gift, program and academic unit worktags.', 'Rules for indirect cost, gift restriction release and endowment distribution.', 'Connectors for the student system and research administration.', 'GAAP or GASB basis with commitment and obligation ledgers.', 'Award burn rate, budget-to-actual and endowment return views.', 'Sponsor billing reconciliations and year-end encumbrance controls.'),
    'sub_sectors': [],
}

PUBLIC_SECTOR = {
    'id': 'public_sector', 'name': 'Public sector', 'group': 'Public and not-for-profit',
    'summary': 'Governments account by fund under appropriation control, report on a modified accrual basis for funds and full accrual for the whole government.',
    'fits': 'State and local government, agencies and public authorities.',
    'decisions': {
        'D1': 'Transaction level with appropriation and fund on every line.',
        'D2': 'Native Workday, with tax and permit systems feeding summarised revenue journals.',
        'D3': 'Modified accrual fund book and full accrual government-wide book side by side.',
        'D4': 'Fund, appropriation, program, function, grant and department are governed and required together.',
        'D5': 'Budget office certifies appropriations; Finance certifies accruals for the full accrual conversion.',
        'D6': 'Treasury pooled cash, due to and due from other funds.',
        'D7': 'Public audit trail and budget-to-actual by appropriation.',
        'D8': 'Budget control blocks spending without funds; commitment and obligation ledgers.',
    },
    'accounts': [
        A('Fund balance', 'D3', r'fund balance'),
        A('Due to and due from other funds', 'D8', r'due (to|from) other funds|interfund'),
        A('Encumbrances', 'D8', r'encumbrance'),
        A('Tax revenue', 'D1', r'tax revenue|property tax|levy'),
        A('Intergovernmental revenue', 'D1', r'intergovernmental|grant revenue'),
        A('Deferred inflows and outflows', 'D3', r'deferred (inflow|outflow)'),
        A('Pooled cash', 'D6', r'pooled cash|cash pool'),
    ],
    'worktags': [
        W('Fund', 'D4', 'General fund, special revenue', ['FUND']),
        W('Appropriation', 'D8', 'Budget authority', ['APPROPRIATION']),
        W('Program', 'D4', 'Public safety, parks', ['PROGRAM']),
        W('Function', 'D4', 'GASB function', [], [r'function']),
        W('Grant', 'D4', 'Federal award', ['GRANT']),
    ],
    'books': [B('Modified accrual book', 'D3', r'modified accrual'), B('Full accrual book', 'D3', r'(?<!modified )accrual basis|full accrual'), B('Commitment ledger', 'D8', r'commitment', ledger=True), B('Obligation ledger', 'D8', r'obligation', ledger=True)],
    'signals': [S('Tax, permit or fee revenue categories', 'D1', 'revenue_category', r'tax|permit|licen[cs]e fee|fine'), S('Lease adjustment book for the fund basis', 'D3', 'book_code', r'lease accounting adjustment')],
    'recipes': [R('RC-01', 'Appropriation load and budget check', 'D8'), R('RC-02', 'Requisition to encumbrance to payment', 'D8'), R('RC-03', 'Tax and permit revenue import', 'D2'), R('RC-04', 'Interfund transfer and pooled cash', 'D6'), R('RC-05', 'Grant drawdown', 'D6'), R('RC-06', 'Modified-to-full accrual conversion', 'D3'), R('RC-07', 'Year-end encumbrance carry forward', 'D8'), R('RC-08', 'Annual report by fund', 'D3')],
    'accelerators': accel('Government chart with fund, appropriation, program and function.', 'Rules for interfund, encumbrance and conversion entries.', 'Connectors for tax, permit and grant systems.', 'Modified and full accrual books with commitment and obligation ledgers.', 'Budget-to-actual by appropriation and fund balance views.', 'Year-end carry forward and audit evidence packs.'),
    'sub_sectors': [],
}

NONPROFIT = {
    'id': 'nonprofit', 'name': 'Not-for-profit', 'group': 'Public and not-for-profit',
    'summary': 'Charities and NGOs track restricted gifts and grants through to programs, and report expenses by function.',
    'fits': 'Charities, foundations, NGOs and membership bodies.',
    'decisions': {
        'D1': 'Transaction level so restricted funds can show how they were spent.',
        'D2': 'Native Workday, with a fundraising CRM feeding gift journals.',
        'D3': 'One GAAP book; restriction class carried as a worktag.',
        'D4': 'Fund, gift, grant, program, donor and function (program, management, fundraising) are governed.',
        'D5': 'Development team certifies pledges and in-kind values.',
        'D6': 'Gift receipts settle in the CRM; grants paid out through Workday.',
        'D7': 'Donor-level lineage for restriction release.',
        'D8': 'Single entity or few; often multi-currency for international NGOs.',
    },
    'accounts': [
        A('Pledges or contributions receivable', 'D6', r'pledge|contributions? receivable'),
        A('Net assets with and without donor restrictions', 'D3', r'net assets'),
        A('Contribution revenue', 'D1', r'contributions? (revenue|income)|donations? (revenue|income)|^contributions$'),
        A('Grants payable', 'D6', r'grants? payable'),
        A('In-kind contributions', 'D5', r'in.kind'),
        A('Release from restriction', 'D3', r'release'),
    ],
    'worktags': [
        W('Fund', 'D4', 'Restricted fund', ['FUND']),
        W('Gift', 'D4', 'Gift id', ['GIFT']),
        W('Grant', 'D4', 'Grant id', ['GRANT']),
        W('Program', 'D4', 'Program', ['PROGRAM']),
        W('Donor', 'D7', 'Donor', ['DONOR']),
        W('Function', 'D3', 'Program, management, fundraising', [], [r'function']),
    ],
    'books': [B('GAAP book', 'D3', r'gaap|common|accrual basis')],
    'signals': [S('Gift journal source', 'D2', 'journal_source', r'gift|donation|contribution')],
    'recipes': [R('RC-01', 'Pledge to gift receipt', 'D6'), R('RC-02', 'Restriction release on spend', 'D3'), R('RC-03', 'Grant award paid out', 'D6'), R('RC-04', 'In-kind gift valuation', 'D5'), R('RC-05', 'Functional expense allocation', 'D3'), R('RC-06', 'Program close and donor report', 'D7')],
    'accelerators': accel('Not-for-profit chart with fund, gift, program and function.', 'Rules for restriction release and functional allocation.', 'Connector for the fundraising CRM.', 'One book with restriction as a dimension.', 'Program spend ratio and fundraising efficiency views.', 'Restricted fund reconciliations.'),
    'sub_sectors': [],
}

PROF_SERVICES = {
    'id': 'prof_services', 'name': 'Professional services', 'group': 'Services and technology',
    'summary': 'Revenue comes from people on projects; Finance needs project costing, unbilled work and margin by engagement.',
    'fits': 'Consulting, agencies, engineering and IT services firms.',
    'decisions': {
        'D1': 'Time, expense and billing at line level by project and worker.',
        'D2': 'Native Workday projects, time tracking, billing and revenue recognition.',
        'D3': 'Primary book with local GAAP and tax adjustments.',
        'D4': 'Project, customer, contract, practice or service line and billable flag are governed.',
        'D5': 'Delivery leads certify percent complete and estimates to complete.',
        'D6': 'Customer invoices and collections in Workday; contractors paid as suppliers.',
        'D7': 'Revenue traces to timesheet and contract line.',
        'D8': 'Practice and company security; intercompany for cross-border staffing.',
    },
    'accounts': [
        A('Unbilled receivables or work in progress', 'D5', r'unbilled|work in progress|\bwip\b'),
        A('Contract assets and liabilities', 'D5', r'contract (asset|liabilit)|deferred revenue|prepaid revenue'),
        A('Billable expenses', 'D1', r'billable'),
        A('Project labour cost and recovery', 'D1', r'project labo'),
        A('Contingent or contract labour', 'D1', r'contingent labo|contract labo|subcontract'),
        A('Retention receivable', 'D6', r'retention receivable'),
        A('Pass-through or agency revenue', 'D3', r'pass.?thr|agency'),
        A('Accrued contractor costs', 'D5', r'accrued (contract|subcontract)'),
    ],
    'worktags': [
        W('Project', 'D4', 'Engagement', ['PROJECT'], [r'project']),
        W('Customer', 'D4', 'Client', ['CUSTOMER']),
        W('Customer contract', 'D4', 'Statement of work', ['CUSTOMER_CONTRACT']),
        W('Practice or service line', 'D4', 'Advisory, delivery', [], [r'practice|service line|division']),
        W('Worker or resource', 'D1', 'Consultant', ['WORKER'], [r'resource']),
        W('Engagement phase or task', 'D1', 'Discovery, build', ['PROJECT_PHASE', 'PROJECT_TASK'], [r'phase|task']),
    ],
    'books': [B('Primary book', 'D3', r'common|primary|accrual basis'), B('Local GAAP adjustments', 'D3', r'local gaap'), B('Tax adjustments', 'D3', r'tax (book|adjust)')],
    'signals': [S('Hourly or fixed-fee service items', 'D1', 'sales_item', r'service|hour|fixed fee|time and material'), S('Services revenue category', 'D5', 'revenue_category', r'service|consult|professional'), S('Project labour posting rule', 'D1', 'posting_rule', r'project labor')],
    'recipes': [R('RC-01', 'Time to project cost', 'D1'), R('RC-02', 'Time and materials billing', 'D6'), R('RC-03', 'Fixed fee percent complete revenue', 'D5'), R('RC-04', 'Billable expense rebill', 'D1'), R('RC-05', 'Unbilled to billed reclassification', 'D5'), R('RC-06', 'Contractor invoice to project', 'D1'), R('RC-07', 'Cross-border staffing intercompany', 'D8'), R('RC-08', 'Engagement margin close', 'D8')],
    'accelerators': accel('Services chart with project, customer, contract and practice.', 'Rules for labour cost, billing and revenue recognition.', 'Connectors for CRM and resource planning.', 'Primary and local GAAP books.', 'Utilisation, realisation and engagement margin views.', 'WIP and unbilled reconciliations.'),
    'sub_sectors': [],
}

SAAS = {
    'id': 'saas', 'name': 'Software and SaaS', 'group': 'Services and technology',
    'summary': 'Subscription, licence and services revenue under ASC 606 or IFRS 15, with capitalised commissions and development cost, run by product and region.',
    'fits': 'Software vendors, SaaS providers and technology companies with a services arm.',
    'decisions': {
        'D1': 'Contract line level for revenue; summarised hosting and usage from billing or metering.',
        'D2': 'Native Workday customer contracts, billing and revenue recognition, with usage imported.',
        'D3': 'US GAAP or IFRS primary book with IFRS, local GAAP and tax adjustment books.',
        'D4': 'Product or sales item, revenue category, customer, contract, region and division are governed.',
        'D5': 'Revenue team certifies standalone selling prices and contract modifications.',
        'D6': 'Invoices and card or direct debit collections in Workday.',
        'D7': 'Revenue waterfall traces to contract lines and performance obligations.',
        'D8': 'Multi-entity, multi-currency with intercompany management fees and cost-plus transfer pricing.',
    },
    'accounts': [
        A('Deferred revenue', 'D5', r'deferred revenue|unearned'),
        A('Unbilled receivables or contract assets', 'D5', r'unbilled|contract asset'),
        A('Deferred contract costs (commissions)', 'D5', r'deferred (contract )?cost|capitali[sz]ed commission'),
        A('Capitalised software or developed technology', 'D5', r'capitali[sz]ed software|developed technology|intangible'),
        A('Hosting cost of revenue', 'D1', r'hosting|cost of (sales|revenue)'),
        A('Royalties', 'D5', r'royalt'),
        A('Stock-based compensation', 'D5', r'stock comp|share.based'),
        A('Management fee (transfer pricing)', 'D8', r'management fee'),
        A('Sales commission expense', 'D5', r'commission'),
        A('Refund or credit note allowance', 'D5', r'refund|credit note|sales allowance|returns'),
    ],
    'worktags': [
        W('Product or sales item', 'D1', 'Platform, add-on module', ['SALES_ITEM'], [r'product']),
        W('Revenue category', 'D1', 'Subscription, services, licence', ['REVENUE_CATEGORY']),
        W('Customer', 'D4', 'Customer', ['CUSTOMER']),
        W('Customer contract', 'D5', 'Order form', ['CUSTOMER_CONTRACT']),
        W('Division', 'D4', 'Products, services', [], [r'division']),
        W('Region', 'D8', 'Americas, EMEA', ['REGION']),
        W('Plan, edition or tier', 'D4', 'Starter, Enterprise', [], [r'plan|edition|tier']),
    ],
    'books': [B('Primary book', 'D3', r'common|primary|accrual basis'), B('IFRS adjustments', 'D3', r'ifrs'), B('Local GAAP adjustments', 'D3', r'local gaap'), B('Tax adjustments', 'D3', r'tax (book|adjust)'), B('Management adjustments', 'D3', r'management')],
    'signals': [S('Subscription or licence revenue category', 'D5', 'revenue_category', r'subscription|licen[cs]e|saas'), S('Deferred revenue posting rule', 'D5', 'posting_rule', r'deferred revenue'), S('Deferred cost posting rule', 'D5', 'posting_rule', r'deferred cost'), S('Hosting and software spend', 'D1', 'spend_category', r'^hosting|^software'), S('Intercompany service revenue category', 'D8', 'revenue_category', r'intercompany'), S('Usage or metering feed', 'D2', 'journal_source', r'usage|meter|billing platform')],
    'recipes': [R('RC-01', 'Subscription billing and ratable revenue', 'D5'), R('RC-02', 'Multi-element allocation by standalone price', 'D5'), R('RC-03', 'Usage or overage billing import', 'D2'), R('RC-04', 'Commission capitalisation and amortisation', 'D5'), R('RC-05', 'Development cost capitalisation', 'D5'), R('RC-06', 'Hosting cost and cloud spend accrual', 'D1'), R('RC-07', 'Intercompany management fee and cost-plus', 'D8'), R('RC-08', 'ARR, deferred revenue roll forward and close', 'D7')],
    'accelerators': accel('SaaS chart with product, revenue category, contract, division and region.', 'Rules for revenue, deferral, commission and capitalisation.', 'Connectors for CRM, billing and usage metering.', 'Primary book with IFRS, local GAAP, tax and management adjustments.', 'ARR, net revenue retention, gross margin and deferred revenue waterfall views.', 'Revenue roll-forward and intercompany reconciliations.'),
    'sub_sectors': [],
}

MANUFACTURING = {
    'id': 'manufacturing', 'name': 'Manufacturing and distribution', 'group': 'Products',
    'summary': 'Inventory and cost of goods dominate; Finance needs standard cost, variances and plant-level margins, usually fed from an MRP or ERP shop floor system.',
    'fits': 'Discrete and process manufacturers, wholesalers and distributors.',
    'decisions': {
        'D1': 'Inventory movements summarised by item group and site; shop floor detail stays in MRP.',
        'D2': 'Production and inventory events from MRP through a rules engine or import; procurement native.',
        'D3': 'Primary book with tax and IFRS adjustments; inventory at standard with variances.',
        'D4': 'Site or plant, item or product family, customer and supplier are governed.',
        'D5': 'Cost accounting certifies standards, overhead rates and inventory reserves.',
        'D6': 'Three-way match with receipts; customer invoicing from shipments.',
        'D7': 'Inventory subledger ties to the ledger each period.',
        'D8': 'Plant and entity security; multi-currency purchasing.',
    },
    'accounts': [
        A('Raw materials inventory', 'D1', r'raw material'),
        A('Work in process inventory', 'D1', r'work in process|\bwip\b'),
        A('Finished goods inventory', 'D1', r'finished goods|inventory'),
        A('Inventory reserve', 'D5', r'inventory reserve|obsolesc'),
        A('Purchase price variance', 'D5', r'purchase price variance|\bppv\b'),
        A('Manufacturing variances', 'D5', r'variance'),
        A('Freight in', 'D1', r'freight'),
        A('Warranty reserve', 'D5', r'warranty'),
    ],
    'worktags': [
        W('Site or plant', 'D8', 'Plant, warehouse', ['LOCATION', 'SITE'], [r'plant|site|warehouse']),
        W('Item or product family', 'D1', 'Product family', ['ITEM', 'SALES_ITEM'], [r'item|product family']),
        W('Customer', 'D4', 'Customer', ['CUSTOMER']),
        W('Supplier', 'D4', 'Supplier', ['SUPPLIER']),
    ],
    'books': [B('Primary book', 'D3', r'common|primary|accrual basis'), B('Tax adjustments', 'D3', r'tax (book|adjust)'), B('IFRS adjustments', 'D3', r'ifrs')],
    'signals': [S('Inventory journal sources', 'D1', 'journal_source', r'^inventory'), S('Production or MRP source', 'D2', 'journal_source', r'production|mrp|work order')],
    'recipes': [R('RC-01', 'Purchase receipt to inventory', 'D1'), R('RC-02', 'Production issue and completion', 'D2'), R('RC-03', 'Standard cost variance capture', 'D5'), R('RC-04', 'Shipment to cost of goods', 'D1'), R('RC-05', 'Inventory reserve review', 'D5'), R('RC-06', 'Landed cost and freight allocation', 'D1'), R('RC-07', 'Warranty accrual', 'D5'), R('RC-08', 'Plant close and margin', 'D8')],
    'accelerators': accel('Manufacturing chart with inventory, variance and plant worktags.', 'Rules for receipts, issues, variances and cost of goods.', 'Connectors for MRP and warehouse systems.', 'Primary book with tax and IFRS adjustments.', 'Gross margin by product, inventory turns and variance views.', 'Inventory subledger reconciliation and count controls.'),
    'sub_sectors': [],
}

RETAIL = {
    'id': 'retail', 'name': 'Retail and consumer', 'group': 'Products',
    'summary': 'High-volume store and online sales summarised from point of sale, with gift card, loyalty and returns liabilities.',
    'fits': 'Store-based and online retailers and consumer brands.',
    'decisions': {
        'D1': 'Daily summaries by store, channel and merchandise category; baskets stay in point of sale.',
        'D2': 'Point of sale and e-commerce feeds through a rules engine; merchandise purchasing native or ERP.',
        'D3': 'Primary book with tax adjustments.',
        'D4': 'Store, channel, merchandise category and brand are governed.',
        'D5': 'Merchandising certifies shrink, markdown and returns reserves.',
        'D6': 'Tender clearing, card settlement and cash deposits reconcile daily.',
        'D7': 'Store-day tie-out from sales audit to ledger.',
        'D8': 'Store and region security.',
    },
    'accounts': [
        A('Merchandise inventory', 'D1', r'merchandise|inventory'),
        A('Inventory shrink', 'D5', r'shrink'),
        A('Gift card liability', 'D5', r'gift card'),
        A('Loyalty liability', 'D5', r'loyalty|reward'),
        A('Sales returns reserve', 'D5', r'returns? reserve|sales returns'),
        A('Tender or card clearing', 'D6', r'clearing|tender|undeposited'),
        A('Markdowns', 'D5', r'markdown|discount'),
    ],
    'worktags': [
        W('Store or location', 'D8', 'Store 101', ['LOCATION', 'STORE'], [r'store']),
        W('Channel', 'D4', 'Store, online, marketplace', [], [r'channel']),
        W('Merchandise category', 'D1', 'Apparel, home', ['SALES_ITEM'], [r'merchandise|category']),
        W('Brand', 'D4', 'Brand', [], [r'brand']),
    ],
    'books': [B('Primary book', 'D3', r'common|primary|accrual basis'), B('Tax adjustments', 'D3', r'tax (book|adjust)')],
    'signals': [S('Point of sale journal source', 'D2', 'journal_source', r'point of sale|\bpos\b|sales audit|customer cash sale')],
    'recipes': [R('RC-01', 'Daily store sales from point of sale', 'D2'), R('RC-02', 'Tender clearing and card settlement', 'D6'), R('RC-03', 'Gift card issue and redemption', 'D5'), R('RC-04', 'Loyalty points accrual', 'D5'), R('RC-05', 'Returns reserve', 'D5'), R('RC-06', 'Shrink and stock count', 'D5'), R('RC-07', 'Store-day close', 'D7')],
    'accelerators': accel('Retail chart with store, channel and merchandise worktags.', 'Rules for sales, tender, gift card and loyalty.', 'Connectors for point of sale and e-commerce.', 'Primary book with tax adjustments.', 'Like-for-like sales, margin and shrink views.', 'Daily cash and tender reconciliations.'),
    'sub_sectors': [],
}

UTILITIES = {
    'id': 'utilities', 'name': 'Energy and utilities', 'group': 'Products',
    'summary': 'Capital-heavy regulated businesses with work orders, regulatory assets and rate-base reporting.',
    'fits': 'Power, gas and water utilities and energy producers.',
    'decisions': {
        'D1': 'Work order and asset level for capital; customer billing summarised.',
        'D2': 'Customer billing and work management feeds; procurement native.',
        'D3': 'GAAP book and a regulatory accounting view.',
        'D4': 'Work order or project, asset, regulatory account, jurisdiction and rate class are governed.',
        'D5': 'Regulatory team certifies deferrals; engineering certifies retirement obligations.',
        'D6': 'Customer collections from the billing system.',
        'D7': 'Capital additions trace to work orders for rate cases.',
        'D8': 'Jurisdiction and entity security.',
    },
    'accounts': [
        A('Regulatory assets and liabilities', 'D3', r'regulatory (asset|liabilit)'),
        A('Construction work in progress', 'D1', r'construction work|\bcwip\b'),
        A('Asset retirement obligation', 'D5', r'asset retirement|\baro\b|decommission'),
        A('Fuel inventory', 'D1', r'fuel'),
        A('Unbilled revenue', 'D5', r'unbilled'),
        A('Customer deposits', 'D6', r'customer deposit'),
    ],
    'worktags': [
        W('Work order or project', 'D1', 'Capital work order', ['PROJECT'], [r'work order']),
        W('Regulatory account', 'D3', 'Uniform system of accounts code', [], [r'ferc|regulatory']),
        W('Jurisdiction', 'D8', 'State commission', [], [r'jurisdiction']),
        W('Rate class', 'D4', 'Residential, commercial', [], [r'rate class']),
    ],
    'books': [B('GAAP book', 'D3', r'gaap|common|accrual basis'), B('Regulatory book', 'D3', r'regulat|ferc')],
    'signals': [S('Customer billing source', 'D2', 'journal_source', r'utility billing|meter|customer information')],
    'recipes': [R('RC-01', 'Work order to capital asset', 'D1'), R('RC-02', 'Allowance for funds used during construction', 'D5'), R('RC-03', 'Regulatory deferral', 'D3'), R('RC-04', 'Unbilled revenue estimate', 'D5'), R('RC-05', 'Retirement obligation accretion', 'D5'), R('RC-06', 'Rate base report', 'D3')],
    'accelerators': accel('Utility chart with work order, regulatory account and jurisdiction.', 'Rules for capitalisation, deferral and accretion.', 'Connectors for billing and work management.', 'GAAP and regulatory books.', 'Rate base, capex and cost per customer views.', 'Work order close-out and capital reconciliations.'),
    'sub_sectors': [],
}

REAL_ESTATE = {
    'id': 'real_estate', 'name': 'Real estate', 'group': 'Products',
    'summary': 'Property owners and managers account by property and lease, with straight-line rent, recoveries and investor reporting.',
    'fits': 'Owners, REITs, property managers and real estate funds.',
    'decisions': {
        'D1': 'Property and lease level; tenant ledgers in the property management system.',
        'D2': 'Rent rolls and tenant billing from property management; capital projects native.',
        'D3': 'GAAP book with fair value or IFRS and tax books.',
        'D4': 'Property, unit or lease, tenant, fund and investor are governed.',
        'D5': 'Valuers certify fair values; asset managers certify recoveries.',
        'D6': 'Tenant receipts and security deposits; investor distributions.',
        'D7': 'Property-level tie-out to the rent roll.',
        'D8': 'Fund and property security; joint venture ownership.',
    },
    'accounts': [
        A('Investment property', 'D5', r'investment property|real estate'),
        A('Straight-line rent receivable', 'D5', r'straight.line'),
        A('Tenant receivables', 'D6', r'tenant receivable'),
        A('Security deposits held', 'D6', r'security deposit'),
        A('Rental income', 'D1', r'rental income|rent revenue'),
        A('Expense recoveries', 'D5', r'(expense|tenant|cam) recover|common area'),
    ],
    'worktags': [
        W('Property', 'D4', 'Building', [], [r'property|building']),
        W('Lease or unit', 'D1', 'Suite 200', [], [r'\blease\b|rental unit|\bsuite\b']),
        W('Fund or vehicle', 'D8', 'Fund III', ['FUND'], [r'fund|vehicle']),
        W('Investor', 'D8', 'Limited partner', [], [r'investor']),
    ],
    'books': [B('GAAP book', 'D3', r'gaap|common|accrual basis'), B('Fair value or IFRS book', 'D3', r'fair value|ifrs'), B('Tax book', 'D3', r'tax (book|adjust)')],
    'signals': [S('Rent roll source', 'D2', 'journal_source', r'\brent\b|rent roll|lease billing|\bproperty\b')],
    'recipes': [R('RC-01', 'Rent roll billing', 'D2'), R('RC-02', 'Straight-line rent adjustment', 'D5'), R('RC-03', 'Recovery reconciliation', 'D5'), R('RC-04', 'Fair value movement', 'D5'), R('RC-05', 'Investor distribution', 'D6')],
    'accelerators': accel('Real estate chart with property, lease, fund and investor.', 'Rules for rent, straight-line and recoveries.', 'Connector for property management.', 'GAAP, fair value and tax books.', 'Net operating income, occupancy and yield views.', 'Rent roll and deposit reconciliations.'),
    'sub_sectors': [],
}

LIFE_SCIENCES = {
    'id': 'life_sciences', 'name': 'Life sciences and pharma', 'group': 'Healthcare',
    'summary': 'Research-led companies that fund clinical studies years before revenue, make product under GMP, and sell through wholesalers with rebates; Finance tracks spend by compound, study and phase, accrues clinical costs from CRO data, and claims R&D tax relief.',
    'fits': 'Pharmaceutical and biotech companies, contract research and manufacturing organisations, and medical device makers with a clinical programme.',
    'decisions': {
        'D1': 'Clinical and research cost at study, compound and phase level; batch and lot detail stay in the manufacturing and quality systems, summarised by product and site.',
        'D2': 'Native Workday for purchasing, payroll and project cost; CRO accruals, ERP inventory and gross-to-net estimates arrive through Accounting Center with one journal source each.',
        'D3': 'US GAAP or IFRS primary book (R&D credits reduce cost or tax expense there) with tax adjustments for the claim workings, IFRS or local GAAP statutory books, and management adjustments.',
        'D4': 'Compound, therapeutic area, clinical study (project), development phase, product and site are governed; every R&D line needs compound and study.',
        'D5': 'Clinical operations certify CRO and site accruals each month; commercial finance certifies rebate and chargeback accruals; the tax team certifies the R&D claim.',
        'D6': 'Investigator and site payments run as supplier settlements against study milestones; wholesaler receipts and chargeback credits reconcile in Workday.',
        'D7': 'Each clinical accrual traces to the CRO work order and patient or visit counts; every batch write-off traces to a quality decision.',
        'D8': 'Entity and site security, with the R&D entity, the manufacturing entity and the commercial entity closing separately; intercompany supply at transfer prices in several currencies.',
    },
    'accounts': [
        A('Clinical trial accrual', 'D5', r'clinical (trial |study )?accru|\bcro accru'),
        A('Clinical study expense', 'D1', r'clinical (trial|study|research) (cost|expense)|investigator (fee|grant)'),
        A('R&D tax credit receivable', 'D3', r'r&d tax|research (and development )?tax (credit|relief)|\brdec\b'),
        A('Acquired in-process R&D', 'D5', r'in.process (r&d|research)|\bipr&d\b'),
        A('Active ingredient and finished pack inventory', 'D1', r'active (pharmaceutical )?ingredient|finished pack'),
        A('Batch rejection and write-off', 'D5', r'batch (reject|write|scrap)|rejected batch'),
        A('Rebate and chargeback accrual', 'D5', r'(customer|government|medicaid|commercial) rebate|rebates and chargebacks|wholesaler chargeback|gross.to.net'),
        A('Milestone and licence revenue', 'D5', r'(development|regulatory|licen[cs]e) milestone|milestone and licen[cs]e|out.licen[cs]'),
    ],
    'worktags': [
        W('Compound or molecule', 'D4', 'LSX-101, LSX-204', [], [r'compound|molecule']),
        W('Therapeutic area', 'D4', 'Oncology, immunology', [], [r'therapeutic area']),
        W('Clinical study', 'D5', 'Phase II study, investigator-led study', ['PROJECT'], [r'clinical (study|trial)']),
        W('Development phase', 'D3', 'Discovery, phase I, phase III, launched', [], [r'development phase|clinical phase']),
        W('Site (lab or plant)', 'D8', 'Research lab, GMP plant', ['LOCATION'], [r'\blab(oratory)?\b|\bplant\b']),
    ],
    'books': [B('Primary book', 'D3', r'common|primary|accrual basis'), B('Tax adjustments', 'D3', r'tax (book|adjust)'), B('IFRS adjustments', 'D3', r'ifrs'), B('Local GAAP adjustments', 'D3', r'local gaap'), B('Management adjustments', 'D3', r'management')],
    'signals': [S('CRO or clinical accrual feed', 'D2', 'journal_source', r'\bcro\b|clinical (trial|study|accrual)'), S('Clinical and research spend categories', 'D1', 'spend_category', r'clinical research|clinical trial|investigator site'), S('Product sales revenue category', 'D1', 'revenue_category', r'product sales'), S('Milestone or royalty revenue category', 'D5', 'revenue_category', r'milestones?$|royalties received|royalty income'), S('Manufacturing or ERP inventory feed', 'D2', 'journal_source', r'\berp\b|batch (release|record)')],
    'recipes': [R('RC-01', 'Clinical trial accrual from CRO and site data', 'D5', 'CRO work order, monthly activity file, accrual, true-up on invoice'), R('RC-02', 'Investigator and site payments', 'D6', 'Visit or milestone reached, supplier invoice, settlement'), R('RC-03', 'R&D cost by compound, study and phase', 'D4', 'Time, purchases and accruals tagged to the study project'), R('RC-04', 'R&D tax credit claim', 'D3', 'Qualifying cost report, claim, tax adjustment book entry'), R('RC-05', 'Batch release, inventory and cost of goods', 'D2', 'ERP batch release, inventory journal, rejection write-off'), R('RC-06', 'Rebate and chargeback accrual', 'D5', 'Gross sales, estimate, wholesaler credit, true-up'), R('RC-07', 'Licensing milestones and royalties', 'D5', 'Milestone met, invoice, royalty report, revenue'), R('RC-08', 'Intercompany supply and close', 'D8', 'Transfer-priced supply, elimination, revaluation, period close')],
    'accelerators': accel('Life sciences chart with compound, therapeutic area, study, phase, product and site worktags.', 'Rules for clinical accruals, R&D capitalisation tests, inventory and gross-to-net.', 'Connectors for CRO data, the manufacturing ERP and wholesaler chargebacks.', 'Primary book with tax (R&D claim workings), IFRS, local GAAP and management adjustments.', 'R&D spend by compound and phase, cost per patient and gross-to-net views.', 'Clinical accrual review, batch write-off sign-off and R&D claim reconciliation.'),
    'sub_sectors': [],
}

INDUSTRIES = [GENERIC, INSURANCE, BANKING, HEALTHCARE, HIGHER_ED, PUBLIC_SECTOR, NONPROFIT, PROF_SERVICES, SAAS, MANUFACTURING, RETAIL, UTILITIES, REAL_ESTATE, LIFE_SCIENCES]


def build():
    ids = [i['id'] for i in INDUSTRIES]
    assert len(ids) == len(set(ids)), 'duplicate industry id'
    dids = {d['id'] for d in DECISIONS}
    for ind in INDUSTRIES:
        assert set(ind['decisions']) == dids, f"{ind['id']} must answer all eight decisions"
        assert len(ind['accelerators']) == 6
        assert isinstance(ind.get('sub_sectors'), list), f"{ind['id']} needs a sub_sectors list"
        for k in ('accounts', 'worktags', 'books', 'signals', 'recipes'):
            for it in ind.get(k, []):
                assert it['d'] in dids, (ind['id'], k, it)
        for sub in ind.get('sub_sectors', []):
            for k in ('accounts', 'worktags', 'recipes'):
                for it in sub.get(k, []):
                    assert it['d'] in dids, (ind['id'], sub['id'], k, it)
    return {
        '_comment': 'IND-001. Built by industry/build.py; do not edit by hand. Industry Financial Data Model frameworks, written in our own words. Public: no tenant data.',
        'version': 1,
        'decisions': DECISIONS,
        'accelerator_kinds': ACCELERATOR_KINDS,
        'industries': INDUSTRIES,
    }


def main():
    text = json.dumps(build(), indent=1, ensure_ascii=False) + '\n'
    if '--check' in sys.argv:
        cur = open(OUT, encoding='utf-8').read() if os.path.exists(OUT) else ''
        if cur != text:
            sys.exit('industry/frameworks.json is stale: run python3 industry/build.py')
        print('industry/frameworks.json is up to date')
        return
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(text)
    print(f'wrote {OUT}: {len(INDUSTRIES)} industries')


if __name__ == '__main__':
    main()
