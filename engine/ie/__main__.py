"""python3 -m ie build <integration folder>   (run from engine/)"""
import json, sys
from . import build

if __name__ == '__main__':
    if len(sys.argv) < 3 or sys.argv[1] != 'build':
        sys.exit(__doc__)
    for folder in sys.argv[2:]:
        print(json.dumps(build.run(folder), indent=2, default=str))
