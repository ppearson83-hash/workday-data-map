"""Run a built outbound integration on a report extract (INT-015: only with a valid sign-off).

    python -m ie.run_integration <integration folder> <raas.json> [--params params.yaml] [--synthetic] [-o out.file]
                                 [--control control.json --runs <folder> [--reissue-by NAME --reissue-reason TEXT]]

Reads <folder>/spec.yaml, <folder>/out/mapping.yaml and <folder>/signoff.yaml. Without a sign-off that matches the
mapping as it stands, it exits with an error naming what is missing. --synthetic runs on test data are exempt and are
marked on stderr; never use it on a real extract.

A money file (a spec with a money block, INT-017) also needs --control, the source's own figures
({"source": "pay_results", "ref": "...", "lines": 0, "totals": {"<amount field>": "0.00"}}), and --runs, a folder
outside any git checkout that keeps one run record per run. The file is written only when its count and totals equal
the source's and the period has not been produced before; a re-issue names a person and a reason. Exit 3 otherwise,
with the run id and reasons on stderr (no amounts).
"""
import argparse, json, os, sys
import yaml
from . import decisions, delta, money, runtime, signoff, validate


def main(argv=None):
    ap = argparse.ArgumentParser(prog='python -m ie.run_integration')
    ap.add_argument('folder')
    ap.add_argument('extract')
    ap.add_argument('--params')
    ap.add_argument('--synthetic', action='store_true')
    ap.add_argument('-o', '--output')
    ap.add_argument('--control', help='INT-017: the source figures a money file must tie to (JSON)')
    ap.add_argument('--runs', help='INT-017: folder for run records, outside any git checkout')
    ap.add_argument('--reissue-by')
    ap.add_argument('--reissue-reason')
    a = ap.parse_args(argv)
    spec = yaml.safe_load(open(os.path.join(a.folder, 'spec.yaml')))
    mapping = yaml.safe_load(open(os.path.join(a.folder, 'out', 'mapping.yaml')))
    if a.synthetic:
        print('SYNTHETIC TEST RUN: exempt from sign-off (INT-015); not for real data', file=sys.stderr)
    else:
        probs = signoff.check(mapping, signoff.load(a.folder), spec, a.folder)
        if probs:
            print(f"{os.path.basename(os.path.normpath(a.folder))}: run refused, sign-off not valid:\n- " + '\n- '.join(probs), file=sys.stderr)
            return 2
    data = json.load(open(a.extract))
    entries = data.get('Report_Entry', data) if isinstance(data, dict) else data
    params = yaml.safe_load(open(a.params)) if a.params else {}
    text = runtime.render(spec, mapping, entries, params)
    if spec.get('money'):
        name = os.path.basename(os.path.normpath(a.folder))
        try:
            if a.output:   # a money file carries amounts and often bank details: never into a git checkout
                try:
                    delta.state_file(os.path.dirname(os.path.abspath(a.output)), 'x')
                except delta.DeltaError:
                    raise money.MoneyRefused('the output file is inside a git checkout; a money file stays outside it')
            if spec['format'].get('xsd') or spec['format'].get('json_schema'):
                # a file the bank or payroll provider would reject must not use up its period (FIN-012, HR-010)
                rep = validate.validate(spec, text)
                if spec['format'].get('json_schema') and not spec['format'].get('xsd') and rep['status'] == 'fail':
                    # Only for a file checked against a published JSON schema (HR-010), never a bank file (xsd): a cell
                    # a register decision leaves blank for the owner to correct is that decision's outcome (INT-013).
                    # When nothing else is wrong the file passes; any other issue, or any other status, still refuses.
                    known = decisions.exception_cells(mapping, entries)
                    left = [i for i in rep['issues'] if (i['row'], i['field']) not in known]
                    rep = {**rep, 'issues': left, 'status': 'fail' if left else 'pass'}
                if rep['status'] != 'pass' or rep.get('notes'):
                    fields = sorted({i['field'] for i in rep['issues']})
                    raise money.MoneyRefused(f"the file fails its schema or spec checks ({len(rep['issues'])} issues, "
                                             f"fields {', '.join(fields) or 'none'}{'; schema not fetched' if rep.get('notes') else ''})")
            if not (a.control and a.runs):
                raise money.MoneyRefused('a money file needs --control (the source figures) and --runs (the run records folder)')
            reissue = {'by': a.reissue_by, 'reason': a.reissue_reason} if (a.reissue_by or a.reissue_reason) else None
            rec = money.release(spec, mapping, entries, params or {}, money.read_control(a.control, spec), a.runs, reissue,
                                signoff.mapping_sha256(mapping, spec), synthetic=a.synthetic)
        except money.MoneyRefused as e:
            print(f'{name}: run refused: {e}', file=sys.stderr)
            return 3
        if rec['status'] != 'cleared':
            print(f"{name}: run {rec['run_id']} refused, no file written:\n- " + '\n- '.join(rec['reasons']), file=sys.stderr)
            return 3
        print(f"{name}: run {rec['run_id']} cleared, figures tie to {rec['source']['ref']}", file=sys.stderr)
    if a.output:
        open(a.output, 'w', newline='').write(text)
    else:
        sys.stdout.write(text)
    if spec.get('money'):   # only now has the period been produced
        money.released(a.runs, rec, 'run_integration')
    return 0


if __name__ == '__main__':
    sys.exit(main())
