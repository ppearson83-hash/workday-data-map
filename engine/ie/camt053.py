"""FIN-012: a bank statement in ISO 20022 camt.053 (BankToCustomerStatement), read for the Finance module's bank
reconciliation. The statement is taken whole or not at all.

A file is accepted only when every statement in it adds up: the opening booked balance plus the booked entries
(credits add, debits take away) equals the closing booked balance, and, where the bank gives them, the entry count,
the sum of entries and the net entry amount in its transaction summary agree with the entries. Any problem in any
statement refuses the whole file and nothing is handed on, so a reconciliation never starts from half a statement.
Refusal messages name the statement and entry positions, never amounts or account numbers (safe for a public log).

The output is what the Finance module stores (its schema owns the tables and the import):

    {"statements": [{"id", "account_iban", "currency", "created_at", "file_sha256",
                     "opening": {"amount", "date"}, "closing": {"amount", "date"},
                     "lines": [{"seq", "booked_on", "amount", "currency", "reference", "end_to_end_id",
                                "counterparty", "remittance", "raw"}]}]}

Amounts are exact decimals written as text, signed: a credit is positive, a debit negative, and a balance is
negative when the bank marks it DBIT (overdrawn). reference is the bank's own reference for the entry (AcctSvcrRef,
else NtryRef); end_to_end_id is the id our pain.001 file gave the payment, when the bank returns it, which is what
reconciliation matches on. raw keeps the whole entry as the bank sent it (the XML text). file_sha256 is the SHA-256 of
the file's bytes as read (64 lowercase hex), the same on every statement of the file; the Finance import stores it.

    python3 -m ie camt053 <statement.xml> [-o <out.json outside any git checkout>]

Exit 3 when the file is refused, with the reasons on stderr. No camt.053 schema is held in this repository, so the
checks below are made in code; the bank's file is read with no network and no entity expansion.
"""
import hashlib, json, re, sys
from decimal import Decimal, InvalidOperation
from lxml import etree
from .money import CTX

AMOUNT = re.compile(r'\d{1,18}(\.\d{1,5})?')   # ISO 20022 ActiveOrHistoricCurrencyAndAmount: 18 digits, 5 decimals
CCY = re.compile(r'[A-Z]{3}')

NS = re.compile(r'urn:iso:std:iso:20022:tech:xsd:camt\.053\.001\.\d{2}')
OPENING, CLOSING = ('OPBD', 'PRCD'), ('CLBD',)


class StatementRefused(ValueError):
    """The file is refused whole. The message carries statement ids and positions only."""


def _parse(text):
    # Comments and processing instructions are dropped so an amount split by one reads whole; a DOCTYPE (where an
    # entity could hide part of a value) is refused, and libxml's own message, which can quote the file, is not shown.
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False,
                             remove_comments=True, remove_pis=True)
    try:
        doc = etree.fromstring(text.encode('utf-8') if isinstance(text, str) else text, parser)
    except etree.XMLSyntaxError as e:
        line, col = (e.position or (0, 0))[:2]
        raise StatementRefused(f'statement file refused: not well-formed XML (line {line}, column {col})')
    if doc.getroottree().docinfo.doctype:
        raise StatementRefused('statement file refused: it has a DOCTYPE, which a bank statement does not need')
    return doc


def _amount(el, ns):
    """(signed Decimal, currency) of an element holding Amt and CdtDbtInd, or (None, None)."""
    if el is None:
        return None, None
    a, ind = el.find(f'{{{ns}}}Amt'), (el.findtext(f'{{{ns}}}CdtDbtInd') or '').strip()
    if a is None or ind not in ('CRDT', 'DBIT') or len(a):
        return None, None
    v = (a.text or '').strip()
    if not AMOUNT.fullmatch(v) or len(v.replace('.', '')) > 18:
        return None, None
    n = Decimal(v)
    return (n if ind == 'CRDT' else -n), (a.get('Ccy') or '').strip()


def _date(el, ns):
    """The date of a Dt / BookgDt element (Dt or DtTm child), as YYYY-MM-DD, or ''."""
    if el is None:
        return ''
    v = (el.findtext(f'{{{ns}}}Dt') or el.findtext(f'{{{ns}}}DtTm') or '').strip()
    return v[:10] if re.fullmatch(r'\d{4}-\d{2}-\d{2}(T.*)?', v) else ''


def _status(ntry, ns):
    """BOOK, PDNG, INFO: camt.053.001.02 writes <Sts>BOOK</Sts>, later versions <Sts><Cd>BOOK</Cd></Sts>."""
    s = ntry.find(f'{{{ns}}}Sts')
    if s is None:
        return ''
    return (s.findtext(f'{{{ns}}}Cd') or s.text or '').strip()


def _first(el, ns, *paths):
    for p in paths:
        v = el.findtext(p.replace('{ns}', f'{{{ns}}}'))
        if v and v.strip():
            return v.strip()
    return ''


def _balance(stmt, ns, codes):
    out = []
    for b in stmt.findall(f'{{{ns}}}Bal'):
        code = (b.findtext(f'{{{ns}}}Tp/{{{ns}}}CdOrPrtry/{{{ns}}}Cd') or '').strip()
        if code in codes:
            out.append(b)
    return out


def read_statement(stmt, ns, n):
    """One Stmt element: (statement dict, problems)."""
    p = []
    sid = (stmt.findtext(f'{{{ns}}}Id') or '').strip()
    where = f'statement {sid or n}'
    if not sid:
        p.append(f'statement {n}: no Id')
    iban = _first(stmt, ns, '{ns}Acct/{ns}Id/{ns}IBAN', '{ns}Acct/{ns}Id/{ns}Othr/{ns}Id')
    if not iban:
        p.append(f'{where}: no account id (Acct/Id)')
    bal = {}
    for name, codes in (('opening', OPENING), ('closing', CLOSING)):
        hits = _balance(stmt, ns, codes)
        if len(hits) != 1:
            p.append(f"{where}: {len(hits)} {name} booked balances ({'/'.join(codes)}), needs exactly one")
            continue
        amt, ccy = _amount(hits[0], ns)
        if amt is None:
            p.append(f'{where}: {name} balance has no readable amount and credit/debit indicator')
            continue
        bal[name] = {'amount': amt, 'currency': ccy, 'date': _date(hits[0].find(f'{{{ns}}}Dt'), ns)}
    ccy = (stmt.findtext(f'{{{ns}}}Acct/{{{ns}}}Ccy') or '').strip() or (bal.get('opening') or {}).get('currency', '')
    if not CCY.fullmatch(ccy):
        p.append(f'{where}: no account currency (Acct/Ccy or the balance currency)')
    for name, b in bal.items():
        if b['currency'] != ccy:
            p.append(f'{where}: {name} balance currency differs from the account currency')
    lines, net, gross = [], Decimal(0), Decimal(0)
    for i, ntry in enumerate(stmt.findall(f'{{{ns}}}Ntry'), 1):
        amt, eccy = _amount(ntry, ns)
        if amt is None:
            p.append(f'{where}, entry {i}: no readable amount and credit/debit indicator')
            continue
        if eccy != ccy:
            p.append(f'{where}, entry {i}: currency differs from the account currency')
        st = _status(ntry, ns)
        if st != 'BOOK':
            p.append(f'{where}, entry {i}: status {st or "missing"}, a statement holds booked entries only')
        booked = _date(ntry.find(f'{{{ns}}}BookgDt'), ns)
        if not booked:
            p.append(f'{where}, entry {i}: no booking date')
        net = CTX.add(net, amt)        # exact: CTX traps rounding
        gross = CTX.add(gross, abs(amt))
        tx = '{ns}NtryDtls/{ns}TxDtls/'
        counter = ('{ns}Dbtr', '{ns}Dbtr/{ns}Pty') if amt > 0 else ('{ns}Cdtr', '{ns}Cdtr/{ns}Pty')
        lines.append({
            'seq': i, 'booked_on': booked, 'amount': str(amt), 'currency': eccy,
            'reference': _first(ntry, ns, '{ns}AcctSvcrRef', '{ns}NtryRef'),
            'end_to_end_id': _first(ntry, ns, tx + '{ns}Refs/{ns}EndToEndId'),
            'counterparty': _first(ntry, ns, *[tx + '{ns}RltdPties/' + c + '/{ns}Nm' for c in counter]),
            'remittance': '; '.join(u.text.strip() for u in ntry.iterfind(f'.//{{{ns}}}RmtInf/{{{ns}}}Ustrd') if u.text and u.text.strip()),
            'raw': etree.tostring(ntry, encoding='unicode'),
        })
    if 'opening' in bal and 'closing' in bal and CTX.add(bal['opening']['amount'], net) != bal['closing']['amount']:
        p.append(f'{where}: opening balance plus the entries does not equal the closing balance')
    summ = stmt.find(f'{{{ns}}}TxsSummry')
    if summ is not None:   # the bank's own summary, when given, must agree with the entries
        tot = summ.find(f'{{{ns}}}TtlNtries')
        if tot is not None:
            nb = (tot.findtext(f'{{{ns}}}NbOfNtries') or '').strip()
            if nb and nb != str(len(stmt.findall(f'{{{ns}}}Ntry'))):
                p.append(f'{where}: the summary entry count does not equal the number of entries')
            s = (tot.findtext(f'{{{ns}}}Sum') or '').strip()
            if s and (not AMOUNT.fullmatch(s) or Decimal(s) != gross):
                p.append(f'{where}: the summary sum of entries does not equal the entries')
            ttl = tot.find(f'{{{ns}}}TtlNetNtry')
            if ttl is not None:
                nn, _ = _amount(ttl, ns)
                if nn is None or nn != net:
                    p.append(f'{where}: the summary net entry amount does not equal the entries')
    out = {'id': sid, 'account_iban': iban, 'currency': ccy,
           'created_at': (stmt.findtext(f'{{{ns}}}CreDtTm') or '').strip(),
           'opening': {k: str(v) if k == 'amount' else v for k, v in (bal.get('opening') or {}).items() if k != 'currency'},
           'closing': {k: str(v) if k == 'amount' else v for k, v in (bal.get('closing') or {}).items() if k != 'currency'},
           'lines': lines}
    return out, p


def read(text):
    """Every statement in the file, or StatementRefused naming every problem (the file is taken whole or not at all)."""
    doc = _parse(text)
    ns = etree.QName(doc).namespace or ''
    if not NS.fullmatch(ns) or etree.QName(doc).localname != 'Document':
        raise StatementRefused('statement file refused: not an ISO 20022 camt.053 Document')
    body = doc.find(f'{{{ns}}}BkToCstmrStmt')
    stmts = [] if body is None else body.findall(f'{{{ns}}}Stmt')
    if not stmts:
        raise StatementRefused('statement file refused: no statements (BkToCstmrStmt/Stmt)')
    out, problems, ids = [], [], set()
    for n, s in enumerate(stmts, 1):
        st, p = read_statement(s, ns, n)
        if st['id'] and st['id'] in ids:
            p.append(f"statement {st['id']}: appears twice in the file")
        ids.add(st['id'])
        out.append(st)
        problems += p
    if problems:
        raise StatementRefused('statement file refused whole, nothing imported:\n- ' + '\n- '.join(problems))
    sha = hashlib.sha256(text if isinstance(text, bytes) else text.encode('utf-8')).hexdigest()
    for st in out:
        st['file_sha256'] = sha
    return {'statements': out}


def main(argv):
    import argparse, os
    from . import delta
    ap = argparse.ArgumentParser(prog='python3 -m ie camt053')
    ap.add_argument('file')
    ap.add_argument('-o', '--output')
    a = ap.parse_args(argv)
    if a.output:
        try:
            delta.state_file(os.path.dirname(os.path.abspath(a.output)), 'x')
        except delta.DeltaError:
            sys.exit('camt053: the output is inside a git checkout; it holds bank statement lines, keep it outside')
    try:
        res = read(open(a.file, 'rb').read())
    except StatementRefused as e:
        print(f'camt053: {e}', file=sys.stderr)
        return 3
    text = json.dumps(res, indent=2, ensure_ascii=False) + '\n'
    if a.output:
        open(a.output, 'w', encoding='utf-8').write(text)
    else:
        sys.stdout.write(text)
    print(f"camt053: {len(res['statements'])} statement(s) balance; "
          f"{sum(len(s['lines']) for s in res['statements'])} lines", file=sys.stderr)
    return 0
