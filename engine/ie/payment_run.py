"""FIN-012: a released payment run, as the Finance module hands it over, turned into a payment file run.

The Finance module (blueprint/finance) owns the payment run: who prepared it, who released it, the supplier bank-detail
hold, and the run's locked count and control sum. Its function fin_payment_run_file_input(run_id) returns one run as
JSON in this shape (the input contract; amounts may be JSON numbers or strings, they are read as exact decimals):

    {"run": {"id": "...", "state": "released", "execution_date": "YYYY-MM-DD", "released_at": "<ISO date-time>"},
     "debtor_account": {"name": "...", "iban": "...", "bic": "...", "currency": "EUR"},
     "payments": [{"end_to_end_id": "...", "amount": "123.45", "currency": "EUR",
                   "creditor": {"name": "...", "iban": "...", "bic": "..."}, "remittance": ["INV-1", "INV-2"]}],
     "count": 1, "control_sum": "123.45"}

count and control_sum are the figures the run held when it was approved, not a recount of payments: the payment file
run (ie.run_integration with a money block, INT-017) ties the file it writes to them and refuses on any difference.

    python3 -m ie payment-run <run.json> <folder outside git>

writes <folder>/entries.json, params.yaml and control.json, the three inputs of
    python3 -m ie.run_integration examples/payment_pain001 <folder>/entries.json --params <folder>/params.yaml \\
        --control <folder>/control.json --runs <runs folder>
which writes the pain.001 file once per run (a second file for the run is refused unless a named person re-issues it).

Nothing here talks to a bank or moves money (SEC-002): a person uploads the file through the bank's own channel.
A run that is not released, mixes currencies, or carries an amount that is not a positive figure in whole cents is
refused whole; the message names the problem and payment positions, never amounts or bank details (safe to log).
"""
import datetime, json, os, re, sys
from decimal import Decimal, InvalidOperation
import yaml
from . import delta

MAX_ID = 35   # ISO 20022 Max35Text: message, payment information and end-to-end ids
AMOUNT = re.compile(r'\d{1,13}(\.\d{1,2})?')    # a payment: whole cents, within the file's 18-digit amount type
TOTAL = re.compile(r'\d{1,16}(\.\d{1,2})?')     # the run's control sum
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')


class RunRefused(ValueError):
    """The hand-off cannot make a payment file. The message carries no amounts or bank details."""


def _amount(v, rx=AMOUNT):
    """Plain decimal text (or a JSON number read as one) of the shape rx allows, as a Decimal; anything else None.
    Exponents, signs, separators and more than two decimals are refused rather than reinterpreted."""
    if isinstance(v, bool) or not isinstance(v, (int, str, Decimal)):
        return None
    if isinstance(v, Decimal):
        if not v.is_finite():
            return None
        v = format(v, 'f')
    v = str(v).strip()
    return Decimal(v) if rx.fullmatch(v) else None


def _obj(v):
    return v if isinstance(v, dict) else {}


def _day(v):
    try:
        return bool(DAY.fullmatch(v)) and bool(datetime.date.fromisoformat(v))
    except ValueError:
        return False


def _moment(v):
    try:
        return 'T' in v and bool(datetime.datetime.fromisoformat(v.replace('Z', '+00:00')))
    except ValueError:
        return False


def _text(d, k):
    v = (d or {}).get(k)
    return v.strip() if isinstance(v, str) else ''


def read(doc):
    """(entries, params, control) for one released payment run. Raises RunRefused listing every problem."""
    if not isinstance(doc, dict):
        raise RunRefused('the payment run hand-off is not a JSON object')
    run, acct, pays = _obj(doc.get('run')), _obj(doc.get('debtor_account')), doc.get('payments')
    p = [f'{k} must be an object' for k in ('run', 'debtor_account') if not isinstance(doc.get(k), dict)]
    rid = _text(run, 'id')
    if not rid or len(rid) > MAX_ID:
        p.append(f'run.id must be 1 to {MAX_ID} characters (it is the file message id)')
    if run.get('state') != 'released':
        p.append('run.state is not released: only a released (approved and locked) run makes a payment file')
    if not _day(_text(run, 'execution_date')):
        p.append('run.execution_date must be a date, YYYY-MM-DD')
    if not _moment(_text(run, 'released_at')):
        p.append('run.released_at must be an ISO date and time, YYYY-MM-DDThh:mm:ss')
    for k in ('name', 'iban', 'bic', 'currency'):
        if not _text(acct, k):
            p.append(f'debtor_account.{k} is missing')
    ccy = _text(acct, 'currency').upper()
    if not isinstance(pays, list) or not pays:
        p.append('payments is empty: a run with nothing to pay makes no file')
        pays = []
    count, ctl = doc.get('count'), _amount(doc.get('control_sum'), TOTAL)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        p.append('count must be the whole number of payments the run held at approval')
    if ctl is None:
        p.append('control_sum must be the decimal total the run held at approval')
    entries, seen = [], set()
    for i, x in enumerate(pays, 1):
        if not isinstance(x, dict) or not isinstance(x.get('creditor'), dict):
            p.append(f'payment {i}: a payment and its creditor must be objects')
        x = _obj(x)
        cred = _obj(x.get('creditor'))
        e2e, amt = _text(x, 'end_to_end_id'), _amount(x.get('amount'))
        if not e2e or len(e2e) > MAX_ID:
            p.append(f'payment {i}: end_to_end_id must be 1 to {MAX_ID} characters')
        elif e2e in seen:
            p.append(f'payment {i}: end_to_end_id repeats an earlier payment')
        seen.add(e2e)
        if amt is None or amt <= 0:
            p.append(f'payment {i}: amount must be a positive figure in whole cents (plain digits, up to 2 decimals)')
        if _text(x, 'currency').upper() != ccy:
            p.append(f'payment {i}: currency differs from the debtor account currency (one file pays in one currency)')
        for k in ('name', 'iban'):
            if not _text(cred, k):
                p.append(f'payment {i}: creditor.{k} is missing')
        refs = x.get('remittance') or []
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            p.append(f'payment {i}: remittance must be a list of invoice references')
            refs = []
        entries.append({'end_to_end_id': e2e, 'amount': format(amt, 'f') if amt is not None else '', 'currency': ccy,
                        'creditor_name': _text(cred, 'name'), 'creditor_iban': _text(cred, 'iban'),
                        'creditor_bic': _text(cred, 'bic'), 'remittance': '; '.join(r.strip() for r in refs if r.strip())})
    if p:
        raise RunRefused('payment run refused, no file made:\n- ' + '\n- '.join(p))
    params = {'payment_run_id': rid, 'created_at': _text(run, 'released_at'), 'execution_date': _text(run, 'execution_date'),
              'debtor_name': _text(acct, 'name'), 'debtor_iban': _text(acct, 'iban'), 'debtor_bic': _text(acct, 'bic')}
    control = {'source': 'payment_run', 'ref': rid, 'lines': count, 'totals': {'amount': format(ctl, 'f')}}
    return entries, params, control


def load(path):
    """Read the hand-off with every JSON number as an exact decimal (a float would lose cents)."""
    with open(path, encoding='utf-8') as f:
        return json.load(f, parse_float=Decimal)


def main(argv):
    if len(argv) != 2:
        sys.exit('python3 -m ie payment-run <run.json> <folder outside any git checkout>')
    src, out = argv
    try:
        delta.state_file(out, 'x')
    except delta.DeltaError:
        sys.exit('payment-run: the output folder is inside a git checkout; it will hold bank details, keep it outside')
    try:
        entries, params, control = read(load(src))
    except RunRefused as e:
        print(f'payment-run: {e}', file=sys.stderr)
        return 3
    os.makedirs(out, exist_ok=True)
    json.dump(entries, open(os.path.join(out, 'entries.json'), 'w'), indent=2, ensure_ascii=False)
    open(os.path.join(out, 'params.yaml'), 'w').write(yaml.safe_dump(params, sort_keys=False, allow_unicode=True))
    json.dump(control, open(os.path.join(out, 'control.json'), 'w'), indent=2)
    print(f"payment-run: run {params['payment_run_id']}: {len(entries)} payments written to {out}", file=sys.stderr)
    return 0
