"""python3 -m ie build <integration folder>   (run from engine/)
python3 -m ie ingest <supplier sample>      (PII gate before any model reads it; see ie/ingest.py)
python3 -m ie convert-all                   (rebuild ingest/out/*.spec.yaml from ingest/conversions.yaml; INT-002)
python3 -m ie check-spec <spec.yaml> ...    (Interface Spec Model checks; lists fields marked unsure)
python3 -m ie export <integration folder>   (FDD, TDD, disclosure record and staff sheet as editable .docx; INT-008)
python3 -m ie signoff <integration folder>  (write signoff.yaml for the current mapping, for the owners to sign; INT-015)
python3 -m ie target <area> <table>         (a blueprint table as an extract spec.yaml, printed; INT-019)
python3 -m ie payment-run <run.json> <dir>  (a released payment run as pain.001 run inputs, outside git; FIN-012)
python3 -m ie camt053 <statement.xml>       (a camt.053 statement, taken whole only if it balances; FIN-012)
python3 -m ie payroll-export <plan.json> <dir> --payroll-calendar-id ID --earnings-rate-id ID
                                            (a payroll period from the core as export run inputs and report; HR-010)
python3 -m ie payroll-export-verify <plan.json> <file>   (the file's sha256 for the export record; HR-010)"""
import json, sys

if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'ingest':
        from . import ingest
        sys.exit(ingest.main(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] == 'payment-run':
        from . import payment_run
        sys.exit(payment_run.main(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] in ('payroll-export', 'payroll-export-verify'):
        from . import payroll_export
        sys.exit((payroll_export.main if sys.argv[1] == 'payroll-export' else payroll_export.verify)(sys.argv[2:]))
    if len(sys.argv) >= 2 and sys.argv[1] == 'camt053':
        from . import camt053
        sys.exit(camt053.main(sys.argv[2:]))
    if len(sys.argv) == 2 and sys.argv[1] == 'convert-all':
        from . import adapters
        print('\n'.join(adapters.convert_all()))
        sys.exit(0)
    if len(sys.argv) >= 3 and sys.argv[1] == 'check-spec':
        import yaml
        from . import specmodel
        bad = 0
        for p in sys.argv[2:]:
            s = yaml.safe_load(open(p))
            probs = specmodel.validate(s)
            bad += bool(probs)
            print(f"{p}: {'valid' if not probs else 'INVALID'}")
            for x in probs:
                print(f'  - {x}')
            for r, f, why in specmodel.unsure(s):
                print(f'  ? {r}.{f}: {why}')
        sys.exit(1 if bad else 0)
    if len(sys.argv) >= 3 and sys.argv[1] == 'export':
        from . import export
        for f in sys.argv[2:]:
            print('\n'.join(export.export(f)))
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == 'signoff':
        from . import signoff
        doc = signoff.request(sys.argv[2])
        print(f"{sys.argv[2]}/signoff.yaml: mapping {doc['mapping_sha256'][:12]}, roles {', '.join(s['role'] for s in doc['signed'])}")
        sys.exit(0)
    if len(sys.argv) == 4 and sys.argv[1] == 'target':
        import yaml
        from . import target_table
        sys.stdout.write(target_table.HEADER + yaml.safe_dump(target_table.spec_for(sys.argv[2], sys.argv[3]), sort_keys=False, allow_unicode=True, width=140))
        sys.exit(0)
    if len(sys.argv) < 3 or sys.argv[1] != 'build':
        sys.exit(__doc__)
    from . import build   # imported here: the run-time commands above need none of the build's packages
    bad = []
    for folder in sys.argv[2:]:
        try:
            r = build.run(folder)
        except (build.SpecNotReady, build.DecisionMissing) as e:
            sys.exit(str(e))
        print(json.dumps(r, indent=2, default=str))
        bad += [f"{folder}: field {c['field']} uses {c['column']} ({c['via']}): {c['error']}" for c in r['catalog_check']]
    from . import disclosure   # INT-014: one register per folder of integrations, rebuilt with every build
    import os
    for root in sorted({os.path.dirname(os.path.abspath(os.path.normpath(f))) for f in sys.argv[2:]}):
        disclosure.write_register(root)
    if bad:
        sys.exit('Catalog columns missing:\n' + '\n'.join(bad))
