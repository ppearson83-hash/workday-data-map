#!/usr/bin/env python3
"""Status helper for the backlog thread.
  st.py set <status> ID [ID...]        set item status in the area files
  st.py pr add <n> <state> <title...>  add or update an open pull request row
  st.py pr rm <n> [n...]               remove merged or closed pull requests
Then rebuilds the generated files. Does not commit."""
import json, glob, os, subprocess, sys
R = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPO = "https://github.com/ppearson83-hash/workday-data-map"
a = sys.argv[1:]
if a[0] == "set":
    want, hit = set(a[2:]), set()
    for f in glob.glob(os.path.join(R, "backlog/areas/*.json")):
        d = json.load(open(f)); ch = False
        for i in d["items"]:
            if i["id"] in want: i["status"] = a[1]; hit.add(i["id"]); ch = True
        if ch: json.dump(d, open(f, "w"), indent=1, ensure_ascii=False)
    assert hit == want, f"unknown ids {want - hit}"
elif a[0] == "pr":
    f = os.path.join(R, "backlog/open_prs.json"); p = json.load(open(f))
    if a[1] == "add":
        n = int(a[2]); p = [x for x in p if x["number"] != n]
        p.append({"number": n, "title": " ".join(a[4:]), "state": a[3], "link": f"{REPO}/pull/{n}"})
    else:
        p = [x for x in p if x["number"] not in {int(n) for n in a[2:]}]
    json.dump(sorted(p, key=lambda x: x["number"]), open(f, "w"), indent=1)
subprocess.run([sys.executable, os.path.join(R, "backlog/build_backlog.py")], stdout=subprocess.DEVNULL, check=True)
