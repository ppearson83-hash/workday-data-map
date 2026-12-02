#!/usr/bin/env python3
"""Add --hash lines to an exact-pin lock file (SEC-018).

Usage: python3 .github/scripts/hash_lock.py requirements.lock [engine/requirements.lock ...]

Each 'name==version' line gets the sha256 of every file PyPI publishes for that release
(all wheels and the sdist), so `pip install --require-hashes -r <lock>` works on any platform
while refusing a file whose bytes differ from what was locked. Comment lines are kept.
To upgrade a package: change its version, rerun this script, commit both.
"""
import json
import re
import sys
import urllib.request

PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==([^\s\\;]+)")


def hashes(name, version):
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=60) as r:
        data = json.load(r)
    out = sorted({f["digests"]["sha256"] for f in data["urls"] if not f.get("yanked")})
    if not out:
        raise SystemExit(f"{name}=={version}: PyPI lists no files")
    return out


def rewrite(path):
    lines = open(path, encoding="utf-8").read().splitlines()
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        i += 1
        # drop any existing continuation (hash) lines for this entry
        cont = line.rstrip().endswith("\\")
        line = line.rstrip().rstrip("\\").rstrip()
        while cont and i < len(lines):
            cont = lines[i].rstrip().endswith("\\")
            i += 1
        m = PIN.match(line.strip())
        if not m:
            out.append(line)
            continue
        name, version = m.groups()
        hs = hashes(name, version)
        out.append(f"{name}=={version} \\")
        out.extend(f"    --hash=sha256:{h}" + (" \\" if n < len(hs) - 1 else "") for n, h in enumerate(hs))
        print(f"{path}: {name}=={version} ({len(hs)} files)")
    open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")


if __name__ == "__main__":
    for p in sys.argv[1:] or ["requirements.lock"]:
        rewrite(p)
