"""FIN-013: read a payroll results file (spec.yaml) into the payload fin_payroll_import takes.

  python3 blueprint/finance/payroll/load.py FILE --provider NAME [--replaces IMPORT_ID --reason TEXT]
                                            [--source-totals totals.json] > payload.json

Checks the file against the spec with the integration engine's own validator (layout, types, and every trailer total
against the detail lines), then the sidecar FILE.ctl (record count and total gross). Any problem stops with exit 1 and
nothing is written. The payload is then sent by a person with a finance role in the company:
  select fin_payroll_import(:'payload'::jsonb);
which checks the control totals again, so a payload edited by hand is refused as well. Prints no pay amounts to the
terminal on failure, only field names and row numbers.
"""
import argparse
import csv
import hashlib
import io
import json
import sys
from decimal import Decimal
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'engine'))
from ie import specmodel, validate  # noqa: E402


class Refused(ValueError):
    pass


def spec():
    return yaml.safe_load((HERE / 'spec.yaml').read_text(encoding='utf-8'))


def build(raw: bytes, ctl: dict, provider: str, file_name: str = None, replaces: str = None, reason: str = None,
          source_totals: dict = None) -> dict:
    s = spec()
    problems = specmodel.validate(s)
    if problems:
        raise Refused(f'spec: {problems}')
    text = raw.decode('utf-8')
    rep = validate.validate_csv(s, text)
    if rep['status'] != 'pass':
        raise Refused('file: ' + '; '.join(f"row {i['row']} {i['field']}: {i['error'].split(' does not equal')[0]}"
                                           for i in rep['issues'][:20]))
    rows = list(csv.reader(io.StringIO(text, newline='')))
    head, details, trail = rows[0], rows[1:-1], rows[-1]
    c = s['control']
    if int(ctl.get(c['count_key'], -1)) != len(details) or Decimal(str(ctl.get(c['total_key']))) != sum(Decimal(d[2]) for d in details):
        raise Refused(f"control file: {c['count_key']} or {c['total_key']} does not match the file")
    lines = [{'worker_number': d[1], 'gross': float(d[2]), 'net': float(d[3]), 'employer_tax': float(d[4]),
              'employer_pension': float(d[5])} for d in details]
    p = {'company_code': head[1], 'period_start': head[2], 'period_end': head[3], 'pay_date': head[4],
         'provider': provider, 'file_name': file_name, 'file_sha256': hashlib.sha256(raw).hexdigest(),
         'trailer': {'records': int(trail[1]), 'headcount': int(trail[2]), 'gross': float(trail[3]), 'net': float(trail[4]),
                     'employer_cost': float(Decimal(trail[5]) + Decimal(trail[6]))},
         'lines': lines}
    if source_totals:
        p['source_totals'] = source_totals
    if replaces:
        p['replaces'], p['reason'] = replaces, reason
    return {k: v for k, v in p.items() if v is not None}


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('file')
    a.add_argument('--provider', required=True)
    a.add_argument('--replaces')
    a.add_argument('--reason')
    a.add_argument('--source-totals')
    o = a.parse_args(argv)
    f = Path(o.file)
    try:
        ctl = json.loads(Path(str(f) + '.ctl').read_text(encoding='utf-8'))
        st = json.loads(Path(o.source_totals).read_text(encoding='utf-8')) if o.source_totals else None
        print(json.dumps(build(f.read_bytes(), ctl, o.provider, f.name, o.replaces, o.reason, st)))
    except (Refused, OSError, ValueError) as e:
        print(f'refused, nothing loaded: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
