"""Run a built outbound integration on a report extract (INT-015: only with a valid sign-off).

    python -m ie.run_integration <integration folder> <raas.json> [--params params.yaml] [--synthetic] [-o out.file]

Reads <folder>/spec.yaml, <folder>/out/mapping.yaml and <folder>/signoff.yaml. Without a sign-off that matches the
mapping as it stands, it exits with an error naming what is missing. --synthetic runs on test data are exempt and are
marked on stderr; never use it on a real extract.
"""
import argparse, json, os, sys
import yaml
from . import runtime, signoff


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m ie.run_integration')
    ap.add_argument('folder')
    ap.add_argument('extract')
    ap.add_argument('--params')
    ap.add_argument('--synthetic', action='store_true')
    ap.add_argument('-o', '--output')
    a = ap.parse_args(argv)
    spec = yaml.safe_load(open(os.path.join(a.folder, 'spec.yaml')))
    mapping = yaml.safe_load(open(os.path.join(a.folder, 'out', 'mapping.yaml')))
    if a.synthetic:
        print('SYNTHETIC TEST RUN: exempt from sign-off (INT-015); not for real data', file=sys.stderr)
    else:
        probs = signoff.check(mapping, signoff.load(a.folder), spec)
        if probs:
            print(f"{os.path.basename(os.path.normpath(a.folder))}: run refused, sign-off not valid:\n- " + '\n- '.join(probs), file=sys.stderr)
            return 2
    data = json.load(open(a.extract))
    entries = data.get('Report_Entry', data) if isinstance(data, dict) else data
    params = yaml.safe_load(open(a.params)) if a.params else {}
    text = runtime.render(spec, mapping, entries, params)
    if a.output:
        open(a.output, 'w', newline='').write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
