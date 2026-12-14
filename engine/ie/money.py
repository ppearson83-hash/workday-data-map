"""INT-017: money-carrying files tie to a source total, a period is produced once, and test output is masked.

A spec that carries pay, pension contributions or payments declares where its control figures come from:

    money:
      control_source: pay_results        # pay_results | payment_run | ledger_control | payroll_export
      amounts: [employer_contributions_amount, ...]   # detail fields whose totals must tie
      period: [employer_id, pay_period_end]           # launch parameters that name one period's file
      minor_units: 2                                  # optional (INT-011): the file writes amounts in pence/cents

Every run writes a run record: the source figures (from the control file the payroll, payment run or ledger gives:
`lines`, the number of detail records, and a total per amount field), the same figures counted from the file as
written, and the difference. A run
whose figures differ by any amount is refused and no file is written. A period that already has a released run is
refused with that run's id, unless the run is a re-issue naming a person and a reason, which the record keeps.

Run records hold totals, so they live in a runs folder outside any git checkout (the same rule as delta state), except
the build's synthetic test record, out/test/run_record.json, which is the evidence the finance owner signs (INT-015).
"""
import datetime, decimal, hashlib, json, os, re
from decimal import Decimal, InvalidOperation
from . import delta, runtime

# sums never round: 60 digits holds any payroll total with its pence
CTX = decimal.Context(prec=60, traps=[decimal.InvalidOperation, decimal.Inexact, decimal.Overflow])

CONTROL_SOURCES = ('pay_results', 'payment_run', 'ledger_control', 'payroll_export')   # payroll_export: the locked HR export record (HR-010)
MASKED_CLASSES = ('bank', 'gov_id')


class MoneyRefused(Exception):
    """A money run that must not produce a file. The message is fixed text plus ids: safe for a public log."""


def validate_spec(spec):
    """Problems with a spec's money block ([] when it has none or it is valid)."""
    if 'money' not in spec:
        return []
    m, p = spec['money'], []
    detail = {f.get('id'): f for r in (spec.get('records') or []) if r.get('occurs', 'per_worker') != 'once' for f in r.get('fields') or []}
    if spec.get('direction') == 'inbound':
        return ['money applies to outbound specs only (an inbound load ties to its supplier control file, INT-009)']
    if not isinstance(m, dict) or set(m) - {'control_source', 'amounts', 'period', 'minor_units'}:
        return ['money takes control_source, amounts, period and minor_units only']
    if 'minor_units' in m and (not isinstance(m['minor_units'], int) or isinstance(m['minor_units'], bool) or not 0 < m['minor_units'] <= 4):
        p.append('money.minor_units must be 1 to 4 (decimal places of the currency the file writes in minor units)')
    if m.get('control_source') not in CONTROL_SOURCES:
        p.append(f"money.control_source must be one of {list(CONTROL_SOURCES)}")
    amounts = m.get('amounts')
    if not isinstance(amounts, list) or not amounts:
        p.append('money.amounts must list the detail fields whose totals tie to the source')
    else:
        for a in amounts:
            if a not in detail:
                p.append(f'money.amounts names {a}, which is not a detail field')
            elif detail[a].get('type') not in ('decimal', 'integer'):
                p.append(f'money.amounts names {a}, which is not a decimal or integer field')
    period = m.get('period')
    if not isinstance(period, list) or not period or not all(isinstance(x, str) and x for x in period):
        p.append('money.period must list the launch parameters that name one period (e.g. [employer_id, pay_period_end])')
    return p


def _num(v):
    try:
        n = Decimal(v) if v != '' else Decimal(0)
    except InvalidOperation:
        return None
    return n if n.is_finite() else None   # NaN and Infinity are not amounts


def _detail_rows(spec, mapping):
    _, det, _ = runtime.layout(spec)
    return {r['field_id']: r for r in runtime.record_rows(mapping, det['id'])}


def file_figures(spec, mapping, entries, params):
    """Record count and a total per amount field, from the values as the runtime writes them into the file. In a
    fixed-width file a value longer than its field would be cut, so it counts as bad: the file would not say it."""
    rows = _detail_rows(spec, mapping)
    _, det, _ = runtime.layout(spec)
    width = {f['id']: (f.get('position') or {}).get('length') for f in det['fields']} if spec['format']['type'] == 'fixed' else {}
    totals, bad = {}, []
    unit = Decimal(10) ** spec['money'].get('minor_units', 0)   # pence in the file, pounds in the source
    for a in spec['money']['amounts']:
        t = Decimal(0)
        for i, e in enumerate(entries):
            v = runtime.field_value(rows[a], e, params)
            n = _num(v)
            if n is None or (width.get(a) and len(v) > width[a]) or (unit != 1 and n != n.to_integral_value()):
                bad.append({'field': a, 'entry': i + 1})
            else:
                t = CTX.add(t, CTX.divide(n, unit))
        totals[a] = str(t)
    return {'lines': len(entries), 'totals': totals}, bad


def extract_figures(spec, mapping, entries):
    """The synthetic test run's source figures: the amounts as they stand in the extract, before any transform. A
    transform that scales, truncates or drops an amount shows as a difference."""
    rows = _detail_rows(spec, mapping)
    totals = {}
    for a in spec['money']['amounts']:
        r = rows[a]
        if r['source']['kind'] not in runtime.INPUT_KINDS:
            totals[a] = None   # not read from the extract: the source total has to come from the control file
            continue
        t = Decimal(0)
        for e in entries:
            n = _num(runtime.raw(e, r['alias']).strip())
            if n is None:   # '1,234.50' is not 0: the source side cannot be counted, so the test record cannot tie
                totals[a] = None
                break
            t = CTX.add(t, n)
        else:
            totals[a] = str(t)
    return {'lines': len(entries), 'totals': totals}


def read_control(path, spec):
    """The source's figures: {source, ref, lines, totals: {field: amount}}: lines is the number of detail records. source must be the spec's control_source."""
    c = json.load(open(path))
    want = spec['money']
    if not isinstance(c, dict) or c.get('source') != want['control_source']:
        raise MoneyRefused(f"control file source must be {want['control_source']}")
    if not str(c.get('ref') or '').strip():
        raise MoneyRefused('control file needs ref: the pay run, payment run or ledger period it was read from')
    if not isinstance(c.get('lines'), int) or isinstance(c.get('lines'), bool):
        raise MoneyRefused('control file lines (the number of detail records) must be a whole number')
    tot = c.get('totals')
    if not isinstance(tot, dict) or set(tot) != set(want['amounts']):
        raise MoneyRefused('control file totals must name exactly the spec\'s money.amounts: ' + ', '.join(want['amounts']))
    for k, v in tot.items():
        if not isinstance(v, str) or v.strip() == '' or _num(v) is None:
            raise MoneyRefused(f'control file total for {k} must be a finite decimal written as text, e.g. "1234.56"')
    return {'source': c['source'], 'ref': str(c['ref']), 'lines': c['lines'], 'totals': dict(tot)}


def compare(source, file):
    """Differences (file minus source); every one must be zero."""
    diff = {'lines': file['lines'] - source['lines'] if source.get('lines') is not None else None, 'totals': {}}
    for k, v in file['totals'].items():
        s = source['totals'].get(k)
        diff['totals'][k] = None if s is None else str(CTX.subtract(Decimal(v), Decimal(s)))
    return diff


def ties(diff):
    return diff['lines'] == 0 and all(v is not None and Decimal(v) == 0 for v in diff['totals'].values())


DAY = re.compile(r'(\d{4}-\d{2}-\d{2})(?:[T ]00:00(?::00(?:\.0+)?)?(?:Z|[+-]00:?00)?)?')


def _period_value(k, v):
    """One period part as text that is the same however the parameter was written: trimmed, a date as YYYY-MM-DD."""
    if isinstance(v, (datetime.date, datetime.datetime)):
        if isinstance(v, datetime.datetime) and (v.hour, v.minute, v.second, v.microsecond) != (0, 0, 0, 0):
            raise MoneyRefused(f'period parameter {k} is a time of day, not a period: give the date')
        return v.strftime('%Y-%m-%d')
    if not isinstance(v, str):   # e.g. YAML reads 0123 as 83: a code must be quoted to keep its digits
        raise MoneyRefused(f'period parameter {k} must be text (quote it in the parameters file)')
    v = v.strip()
    m = DAY.fullmatch(v)
    return m.group(1) if m else v


def period_of(spec, params):
    missing = [k for k in spec['money']['period'] if params.get(k) is None or not str(params.get(k)).strip()]
    if missing:
        raise MoneyRefused('the period is named by launch parameters that were not given: ' + ', '.join(missing))
    return {k: _period_value(k, params[k]) for k in spec['money']['period']}


def runs_folder(runs_dir):
    """Run records hold totals and the period's ids: never inside a git checkout (the same rule as delta state)."""
    try:
        delta.state_file(runs_dir, 'x')
    except delta.DeltaError:
        raise MoneyRefused('the runs folder is inside a git checkout: run records hold totals, keep them where '
                           'engine/host/README.md says state lives')
    return runs_dir


def _period_key(spec_id, period):
    return hashlib.sha256(json.dumps([spec_id, period], sort_keys=True).encode()).hexdigest()[:16]


def ledger(runs_dir, spec_id):
    """Every run record already written for this integration, oldest first. A cleared run counts as released only
    once its <run_id>.released marker exists, which the caller writes after the file is written or delivered."""
    d = os.path.join(runs_dir, re.sub(r'[^A-Za-z0-9.-]+', '_', spec_id))
    if not os.path.isdir(d):
        return d, []
    recs = [json.load(open(os.path.join(d, f))) for f in sorted(os.listdir(d)) if f.endswith('.json')]
    for r in recs:
        if r.get('status') == 'cleared' and os.path.exists(os.path.join(d, f"{r.get('run_id')}.released")):
            r['status'] = 'released'
    return d, sorted(recs, key=lambda r: r.get('seq', 0))


def released(runs_dir, rec, how):
    """Mark a cleared run as released, after its file was written or delivered. Never twice."""
    d, _ = ledger(runs_dir, rec['spec_id'])
    with open(os.path.join(d, f"{rec['run_id']}.released"), 'x') as f:
        f.write(json.dumps({'run_id': rec['run_id'], 'released_by': how}, sort_keys=True) + '\n')
    rec['status'] = 'released'
    return rec


def release(spec, mapping, entries, params, source, runs_dir, reissue=None, mapping_sha256=None, synthetic=False):
    """Check one money run and write its run record. Returns the record; record['status'] is 'cleared' only when the
    figures tie and the period is free (or re-issued with a person and reason). The caller writes or delivers the file
    only then, and calls released() once it has. Synthetic and real runs keep separate periods."""
    runs_folder(runs_dir)
    period = period_of(spec, params)
    d, past = ledger(runs_dir, spec['spec_id'])
    pkey = _period_key(spec['spec_id'], period)
    done = [r for r in past if r.get('period_key') == pkey and r.get('status') == 'released' and bool(r.get('synthetic')) == bool(synthetic)]
    fig, bad = file_figures(spec, mapping, entries, params)
    diff = compare(source, fig)
    seq = (past[-1].get('seq', 0) if past else 0) + 1
    rec = {'run_id': f"{spec['spec_id']}-{seq:05d}", 'seq': seq, 'spec_id': spec['spec_id'], 'period': period, 'period_key': pkey,
           'control_source': spec['money']['control_source'], 'synthetic': bool(synthetic), 'mapping_sha256': mapping_sha256,
           'source': source, 'file': fig, 'difference': diff, 'reasons': []}
    if bad:
        rec['reasons'].append('amount fields hold values that are not numbers: ' + ', '.join(sorted({b['field'] for b in bad})))
    if not ties(diff):
        rec['reasons'].append('the file does not tie to the source: ' + ', '.join(
            ['number of detail records'] * (diff['lines'] != 0) + [k for k, v in diff['totals'].items() if v is None or Decimal(v) != 0]))
    if done:
        first = done[0]['run_id']
        if not reissue:
            rec['reasons'].append(f'period already produced by run {first}; a re-issue needs a named person and a reason')
        elif not (str(reissue.get('by') or '').strip() and str(reissue.get('reason') or '').strip()):
            rec['reasons'].append(f'period already produced by run {first}; the re-issue must name a person and a reason')
        else:
            rec['reissue'] = {'by': str(reissue['by']).strip(), 'reason': str(reissue['reason']).strip(), 'replaces': done[-1]['run_id']}
    elif reissue:
        rec['reasons'].append('re-issue asked for, but no run has released this period')
    rec['status'] = 'refused' if rec['reasons'] else 'cleared'
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{rec['run_id']}.json"), 'x') as f:   # never overwrite a record
        f.write(json.dumps(rec, indent=2, sort_keys=True) + '\n')
    return rec


def test_record(spec, mapping, entries, params, mapping_sha256):
    """The build's synthetic run record (out/test/run_record.json): extract figures against the file's figures."""
    src = {'source': spec['money']['control_source'], 'ref': 'synthetic extract out/test/raas_sample.json', **extract_figures(spec, mapping, entries)}
    fig, bad = file_figures(spec, mapping, entries, params)
    diff = compare(src, fig)
    reasons = (['amount fields hold values that are not numbers: ' + ', '.join(sorted({b['field'] for b in bad}))] if bad else []) + \
              ([] if ties(diff) else ['the file does not tie to the extract'])
    return {'run_id': f"{spec['spec_id']}-test", 'spec_id': spec['spec_id'], 'period': period_of(spec, params),
            'control_source': spec['money']['control_source'], 'synthetic': True, 'mapping_sha256': mapping_sha256,
            'source': src, 'file': fig, 'difference': diff, 'reasons': reasons, 'status': 'refused' if reasons else 'released'}


def mask(v):
    """Keep the last two characters, star the rest (same length, so fixed-width positions hold)."""
    return '*' * max(len(v) - 2, 0) + v[-2:] if len(v) > 2 else '*' * len(v)


def sensitive_values(mapping, entries, params):
    """Every value of a bank or government id field, whatever its source: as read from the extract and as written."""
    vals = set()
    for r in mapping['fields']:
        if r.get('class') not in MASKED_CLASSES:
            continue
        for e in entries or [{}]:
            raw = runtime.raw(e, r['alias']) if r['source']['kind'] in runtime.INPUT_KINDS else ''
            for v in (raw, runtime.field_value(r, e, params)):
                if len(v.strip()) >= 4:   # shorter values would mask unrelated text; real bank and id values are longer
                    vals.add(v)
    return vals


def mask_text(text, values):
    """Committed test output with every bank and government id value masked, longest first so a value that contains
    another is masked whole."""
    for v in sorted(values, key=lambda x: (-len(x), x)):
        text = text.replace(v, mask(v))
    return text
