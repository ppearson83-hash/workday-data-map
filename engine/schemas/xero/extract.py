"""Rebuild the committed extract of Xero's published Payroll UK schema (HR-010).

Xero publishes its Payroll UK API as an OpenAPI document under the MIT licence (github.com/XeroAPI/Xero-OpenAPI,
xero-payroll-uk.yaml). The payroll export validates every record against the component schemas it sends parts of.
Only those components are kept here, unmodified apart from the two mechanical changes JSON Schema needs:
"#/components/schemas/X" references become "#/$defs/X", and the OpenAPI-only keys (example, x-is-date, x-is-datetime,
deprecated) are dropped. Property names, types, formats, enums and required lists are Xero's.

    python3 engine/schemas/xero/extract.py                 download the pinned file, check its sha256, compare
    python3 engine/schemas/xero/extract.py --write          the same, and rewrite payroll-uk.extract.json
    python3 engine/schemas/xero/extract.py --from <yaml>    use a copy already downloaded

The upstream file is pinned by commit and sha256; a different file is refused, so a new Xero version is a reviewed
change to the pins below and to the extract.
"""
import hashlib, json, os, sys, urllib.request
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
COMMIT = '154bf85f474d233d4d65d224690774e5e2504b95'
URL = f'https://raw.githubusercontent.com/XeroAPI/Xero-OpenAPI/{COMMIT}/xero-payroll-uk.yaml'
SHA256 = '3443def67dde52c7c6b6da3a591e58a6590aaf63248a34d3b31e75a10ecf5298'
ROOTS = ['Employee', 'Employment', 'SalaryAndWage']     # the components the export sends parts of
DROP = {'example', 'x-is-date', 'x-is-datetime', 'deprecated'}
OUT = os.path.join(HERE, 'payroll-uk.extract.json')
REF = '#/components/schemas/'


def convert(node, need):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k in DROP:
                continue
            if k == '$ref':
                if not v.startswith(REF):
                    raise ValueError(f'reference {v!r} is not a component schema')
                need.append(v[len(REF):])
                out[k] = '#/$defs/' + v[len(REF):]
            else:
                out[k] = convert(v, need)
        return out
    if isinstance(node, list):
        return [convert(x, need) for x in node]
    return node


def build(text):
    doc = yaml.safe_load(text)
    schemas, defs, todo = doc['components']['schemas'], {}, list(ROOTS)
    while todo:
        name = todo.pop(0)
        if name not in defs:
            defs[name] = convert(schemas[name], todo)
    return {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$comment': 'Extract of the component schemas of Xero Payroll UK (OpenAPI), MIT licence, copyright (c) 2017 '
                    'Xero Developer API. Rebuilt by engine/schemas/xero/extract.py; do not edit by hand.',
        'source': {'url': URL, 'commit': COMMIT, 'sha256': SHA256, 'title': doc['info']['title'],
                   'version': doc['info']['version'], 'licence': 'MIT', 'components': sorted(defs)},
        '$defs': {k: defs[k] for k in sorted(defs)},
    }


def dump(extract):
    return json.dumps(extract, indent=1, ensure_ascii=False) + '\n'


def main(argv):
    src = argv[argv.index('--from') + 1] if '--from' in argv else None
    data = open(src, 'rb').read() if src else urllib.request.urlopen(URL, timeout=60).read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        sys.exit('xero-payroll-uk.yaml: sha256 does not match the pinned file; nothing written')
    text = dump(build(data.decode('utf-8')))
    if '--write' in argv:
        open(OUT, 'w', encoding='utf-8').write(text)
        print(f'{os.path.basename(OUT)}: written')
        return 0
    if not os.path.exists(OUT) or open(OUT, encoding='utf-8').read() != text:
        sys.exit(f'{os.path.basename(OUT)} differs from the pinned upstream file: run with --write and review the change')
    print(f'{os.path.basename(OUT)}: matches the pinned upstream file')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
