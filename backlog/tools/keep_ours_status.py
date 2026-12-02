#!/usr/bin/env python3
"""Settle merge conflicts in area files when every conflict is a status line. Keeps our side.
Exits 1 and changes nothing if any conflict holds anything else."""
import json, re, sys
ok = True
for p in sys.argv[1:]:
    s = open(p).read()
    hunks = re.findall(r'<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n', s, flags=re.S)
    if not hunks or not all(re.fullmatch(r'\s*"status": "\w+",?\n', a) and re.fullmatch(r'\s*"status": "\w+",?\n', b) for a, b in hunks):
        print("not status-only:", p); ok = False; continue
    s = re.sub(r'<<<<<<< [^\n]*\n(.*?)=======\n.*?>>>>>>> [^\n]*\n', r'\1', s, flags=re.S)
    json.loads(s)
    open(p, "w").write(s)
sys.exit(0 if ok else 1)
