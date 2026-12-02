"""python3 -m ie build <integration folder>   (run from engine/)
python3 -m ie ingest <supplier sample>      (PII gate before any model reads it; see ie/ingest.py)"""
import json, sys
from . import build

if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'ingest':
        from . import ingest
        sys.exit(ingest.main(sys.argv[2:]))
    if len(sys.argv) < 3 or sys.argv[1] != 'build':
        sys.exit(__doc__)
    bad = []
    for folder in sys.argv[2:]:
        r = build.run(folder)
        print(json.dumps(r, indent=2, default=str))
        bad += [f"{folder}: field {c['field']} uses {c['column']} ({c['via']}): {c['error']}" for c in r['catalog_check']]
    if bad:
        sys.exit('Catalog columns missing:\n' + '\n'.join(bad))
