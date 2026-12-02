"""Offline helpers (TB-003): python3 -m tb.cli template <object> | check <object> <file.csv>"""
import json, sys
from . import template as T


def main(argv):
    if len(argv) >= 3 and argv[1] == "template":
        t = T.load(argv[2]); print(T.blank_csv(t)); print(T.guide_md(t)); return 0
    if len(argv) >= 4 and argv[1] == "check":
        t = T.load(argv[2]); rows, rejects = T.read(t, open(argv[3], encoding="utf-8-sig").read())
        print(json.dumps({"ok_rows": len(rows), "rejected": rejects}, indent=1)); return 1 if rejects else 0
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
