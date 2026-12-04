#!/usr/bin/env python3
"""Resolve merge conflicts in the shared append-mostly registers (CI-006).

Every module pull request adds rows to architecture/modules.json and security/sensitivity/register.csv, so two
pull requests that land one after the other almost always conflict there even though they touch different rows.
This does a three-way merge by row instead of by line:

* register.csv: a row is keyed on (area, table, column).
* modules.json: merged recursively. Objects member by member; arrays as a sequence of items (an object by its
  "id", anything else by its value), so two pull requests that each add a module, an edge or a "does" line, or
  edit different lines of one module, both keep their change.

A row added, changed or removed on one side only is taken from that side. The same row changed differently on
both sides, or added twice with different content, is a real conflict: nothing is written and the exit code is 1,
so a person resolves it. Text is spliced, never re-serialised, so the hand formatting of both files survives.

Usage (inside a conflicted merge; ours = the checked-out branch, theirs = the branch being merged in):
    merge_registers.py [FILE ...]      resolve and `git add` each named file (default: every conflicted register)
    merge_registers.py unexplained BASE OURS THEIRS RESULT
        paths on stdin; prints each one except a register whose RESULT blob is exactly what this merge makes of
        BASE, OURS and THEIRS. The refresh bot's push job (main's code) uses it so a register it merged is not
        taken for a change beyond merging main, while anything else still is (fail closed: a crash exits non-zero).
"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter
import os
import subprocess
import sys
import tempfile

REGISTERS = {
    "architecture/modules.json": "json",
    "security/sensitivity/register.csv": "csv",
}


class Conflict(Exception):
    pass


def merge_keyed(base, ours, theirs, what):
    """Three-way merge of [(key, text, value)] lists. Keeps ours' order and puts theirs' new items after the
    item that precedes them on theirs' side."""
    b = {k: v for k, _, v in base}
    o = {k: (t, v) for k, t, v in ours}
    t_ = {k: (t, v) for k, t, v in theirs}
    out = []  # [(key, text)]
    for k, text, val in ours:
        if k in t_:
            tval = t_[k][1]
            if tval == val:
                out.append((k, text))
            elif k in b and b[k] == val:
                out.append((k, t_[k][0]))           # changed on theirs only
            elif k in b and b[k] == tval:
                out.append((k, text))               # changed on ours only
            else:
                raise Conflict(f"{what}: {k!r} changed differently on both sides")
        elif k in b:
            if b[k] != val:
                raise Conflict(f"{what}: {k!r} changed on one side and removed on the other")
            # removed on theirs, untouched on ours: drop
        else:
            out.append((k, text))                    # added on ours only
    keys = {k for k, _ in out}
    prev = None
    for k, text, val in theirs:
        if k not in o and k not in b:                # added on theirs only
            if k in keys:
                raise Conflict(f"{what}: {k!r} added twice")
            at = 0 if prev is None else next(
                (i + 1 for i, (kk, _) in enumerate(out) if kk == prev), len(out))
            out.insert(at, (k, text))
            keys.add(k)
        elif k in o and k not in b and o[k][1] != val:
            raise Conflict(f"{what}: {k!r} added on both sides with different content")
        elif k in b and k not in o and b[k] != val:
            raise Conflict(f"{what}: {k!r} removed on one side and changed on the other")
        if k in keys:
            prev = k
    return out


# --- CSV ---------------------------------------------------------------------------------------------------

def csv_rows(text):
    lines = [line for line in text.split("\n")]
    lines = [line + "\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])
    if not lines:
        return "", []
    records = list(csv.reader(io.StringIO(text, newline="")))
    if len(records) != len(lines):
        raise Conflict("register.csv: a record spans lines")
    header, rows = lines[0], []
    for line, fields in zip(lines[1:], records[1:]):
        if not fields:
            raise Conflict("register.csv: empty line")
        rows.append((tuple(fields[:3]), line if line.endswith("\n") else line + "\n", tuple(fields)))
    return header, rows


def merge_csv(base, ours, theirs):
    hb, rb = csv_rows(base)
    ho, ro = csv_rows(ours)
    ht, rt = csv_rows(theirs)
    if ho != ht:
        raise Conflict("register.csv: header differs")
    for name, rows in (("ours", ro), ("theirs", rt)):
        if len({k for k, _, _ in rows}) != len(rows):
            raise Conflict(f"register.csv: duplicate key on {name}")
    return ho + "".join(text for _, text in merge_keyed(rb, ro, rt, "register.csv"))


# --- JSON --------------------------------------------------------------------------------------------------
# Values are merged recursively on the text of the three versions: objects member by member, arrays as a sequence
# of item tokens (an object's "id", or the item itself) merged with `git merge-file`, where two insertions at the
# same place both stay and anything else that overlaps is a conflict. Unchanged text is kept byte for byte.

DEC = json.JSONDecoder()


def _ws(s, i):
    while i < len(s) and s[i] in " \t\r\n":
        i += 1
    return i


def _end(s, i):
    return DEC.raw_decode(s, i)[1]


def members(s, a):
    """[(key, start, end)] for the members of the object starting at s[a]."""
    i, out = _ws(s, a + 1), []
    while s[i] != "}":
        key, i = DEC.raw_decode(s, i)
        i = _ws(s, _ws(s, i) + 1)
        e = _end(s, i)
        out.append((key, i, e))
        i = _ws(s, e)
        if s[i] == ",":
            i = _ws(s, i + 1)
    return out


def items(s, a):
    """[(start, end)] for the items of the array starting at s[a]."""
    i, out = _ws(s, a + 1), []
    while s[i] != "]":
        e = _end(s, i)
        out.append((i, e))
        i = _ws(s, e)
        if s[i] == ",":
            i = _ws(s, i + 1)
    return out


def canon(v):
    """Comparison form: JSON text, so 1, 1.0, true and null never compare equal to each other."""
    return json.dumps(v, sort_keys=True)


def token(v):
    if isinstance(v, dict) and "id" in v:
        return json.dumps({"id": v["id"]})
    return json.dumps(v, sort_keys=True)


def merge_lines(base, ours, theirs, what):
    """Sequence three-way merge of token lists. Both-sides insertions at one place keep both, ours first."""
    with tempfile.TemporaryDirectory() as d:
        paths = []
        for name, toks in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = os.path.join(d, name)
            with open(p, "w") as fh:
                fh.write("".join(t + "\n" for t in toks))
            paths.append(p)
        r = subprocess.run(["git", "merge-file", "-p", "--diff3", *paths], capture_output=True, text=True)
        if r.returncode < 0 or r.returncode > 127:
            raise Conflict(f"{what}: git merge-file failed")
    out, mode, side = [], None, {"o": [], "b": [], "t": []}
    for line in r.stdout.splitlines():
        if line.startswith("<<<<<<< "):
            mode = "o"
        elif line.startswith("||||||| ") and mode == "o":
            mode = "b"
        elif line == "=======" and mode == "b":
            mode = "t"
        elif line.startswith(">>>>>>> ") and mode == "t":
            if side["b"]:
                raise Conflict(f"{what}: overlapping changes")
            out += side["o"] + side["t"]
            mode, side = None, {"o": [], "b": [], "t": []}
        elif mode:
            side[mode].append(line)
        else:
            out.append(line)
    return out


def merge_value(b, bi, o, oi, t, ti, what):
    """Merged text of one value. b/o/t are whole texts, bi/oi/ti the value's start (bi None: absent in base)."""
    oe, te = _end(o, oi), _end(t, ti)
    ov, tv = json.loads(o[oi:oe]), json.loads(t[ti:te])
    oc, tc = canon(ov), canon(tv)
    if oc == tc:
        return o[oi:oe]
    if bi is None:
        raise Conflict(f"{what}: added on both sides with different content")
    bv = json.loads(b[bi:_end(b, bi)])
    bc = canon(bv)
    if bc == tc:
        return o[oi:oe]
    if bc == oc:
        return t[ti:te]
    if isinstance(ov, dict) and isinstance(tv, dict) and isinstance(bv, dict):
        return merge_object(b, bi, o, oi, t, ti, what)
    if isinstance(ov, list) and isinstance(tv, list) and isinstance(bv, list):
        return merge_array(b, bi, o, oi, t, ti, what)
    raise Conflict(f"{what}: changed differently on both sides")


def merge_object(b, bi, o, oi, t, ti, what):
    bm = {k: a for k, a, _ in members(b, bi)} if bi is not None else {}
    om = members(o, oi)
    tm = {k: a for k, a, _ in members(t, ti)}
    if not om:
        raise Conflict(f"{what}: empty on one side")
    pieces, pos = [], oi
    for k, a, e in om:
        pieces.append(o[pos:a])
        pos = e
        if k in tm:
            pieces.append(merge_value(b, bm.get(k), o, a, t, tm[k], f"{what}.{k}"))
        elif k in bm:
            raise Conflict(f"{what}.{k}: removed on one side")
        else:
            pieces.append(o[a:e])                       # added on ours only
    ok = {k for k, _, _ in om}
    added = []
    for k, a in tm.items():
        if k in ok:
            continue
        if k in bm:
            raise Conflict(f"{what}.{k}: removed on one side")
        added.append(f", {json.dumps(k)}: {t[a:_end(t, a)]}")  # added on theirs only
    return "".join(pieces) + "".join(added) + o[pos:_end(o, oi)]


def merge_array(b, bi, o, oi, t, ti, what):
    def parse(s, a):
        rows = []
        for x, y in items(s, a):
            v = json.loads(s[x:y])
            rows.append((token(v), x, v))
        return rows
    br = parse(b, bi) if bi is not None else []
    orows, trows = parse(o, oi), parse(t, ti)
    for name, rows in (("ours", orows), ("theirs", trows), ("base", br)):
        ids = [k for k, _, v in rows if isinstance(v, dict) and "id" in v]
        if len(ids) != len(set(ids)):
            raise Conflict(f"{what}: duplicate id on {name}")
    merged = merge_lines([k for k, _, _ in br], [k for k, _, _ in orows], [k for k, _, _ in trows], what)
    # Each item must appear as often as a clean three-way merge of its counts says: this refuses an item both
    # sides added in different places, and one side deleted while the other moved or changed it.
    cb, co, ct, cm = (Counter(x) for x in ([k for k, _, _ in br], [k for k, _, _ in orows],
                                            [k for k, _, _ in trows], merged))
    for k in set(cb) | set(co) | set(ct):
        want = ct[k] if co[k] == cb[k] else co[k] if ct[k] == cb[k] or co[k] == ct[k] else None
        if want is None or cm[k] != want:
            raise Conflict(f"{what}: {k} added, moved or removed on both sides")
    bmap, omap, tmap = ({k: a for k, a, _ in r} for r in (br, orows, trows))
    kept = set(merged)
    for k, a, v in br:  # an item one side removed must be unchanged on the other
        for rows, s in ((omap, o), (tmap, t)):
            if k not in kept and k in rows and canon(json.loads(s[rows[k]:_end(s, rows[k])])) != canon(v):
                raise Conflict(f"{what}: {k} removed on one side and changed on the other")
    texts = []
    for k in merged:
        if k in omap and k in tmap:
            texts.append(merge_value(b, bmap.get(k), o, omap[k], t, tmap[k], f"{what}[{k}]"))
        elif k in omap:
            texts.append(o[omap[k]:_end(o, omap[k])])
        else:
            texts.append(t[tmap[k]:_end(t, tmap[k])])
    ospans, tspans = items(o, oi), items(t, ti)
    oe = _end(o, oi)
    if not ospans:
        return t[ti:_end(t, ti)] if not texts or len(texts) == len(tspans) else "[" + ", ".join(texts) + "]"
    if len(ospans) > 1:
        sep = o[ospans[0][1]:ospans[1][0]]
    elif len(tspans) > 1:
        sep = t[tspans[0][1]:tspans[1][0]]
    else:
        sep = ", "
    return o[oi:ospans[0][0]] + sep.join(texts) + o[ospans[-1][1]:oe]


def merge_json(base, ours, theirs):
    bi = _ws(base, 0) if base.strip() else None
    oi, ti = _ws(ours, 0), _ws(theirs, 0)
    out = ours[:oi] + merge_value(base, bi, ours, oi, theirs, ti, "modules.json") + ours[_end(ours, oi):]
    json.loads(out)  # must still parse
    return out


MERGERS = {"csv": merge_csv, "json": merge_json}


def raw(spec):
    """Exact bytes of a blob (b"" if absent). Never newline-translated."""
    r = subprocess.run(["git", "cat-file", "blob", spec], capture_output=True)
    return r.stdout if r.returncode == 0 else b""


def text(data):
    return data.decode("utf-8")  # strict; str keeps \r as it is


def stage(n, path):
    return text(raw(f":{n}:{path}"))


def blob(rev, path):
    return text(raw(f"{rev}:{path}"))


def plain_file(rev, path):
    """True when path in rev is an ordinary, non-executable file."""
    r = subprocess.run(["git", "ls-tree", rev, "--", path], capture_output=True, text=True, check=True)
    return r.stdout.split(" ", 2)[:2] == ["100644", "blob"]


def unexplained(base, ours, theirs, result, paths):
    out = []
    for path in paths:
        kind = REGISTERS.get(path)
        if kind:
            try:
                merged = MERGERS[kind](blob(base, path), blob(ours, path), blob(theirs, path))
                if plain_file(result, path) and merged.encode("utf-8") == raw(f"{result}:{path}"):
                    continue
            except (Conflict, ValueError, IndexError):
                pass
        out.append(path)
    return out


def main(argv):
    if argv[:1] == ["unexplained"]:
        if len(argv) != 5:
            print(__doc__, file=sys.stderr)
            return 2
        paths = [p for p in sys.stdin.read().splitlines() if p]
        print("\n".join(unexplained(*argv[1:], paths)))
        return 0
    files = argv or [f for f in subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=U"], capture_output=True, text=True, check=True
    ).stdout.split() if f in REGISTERS]
    failed = False
    for path in files:
        kind = REGISTERS.get(path)
        if kind is None:
            print(f"{path}: not a register this script merges", file=sys.stderr)
            failed = True
            continue
        try:
            merged = MERGERS[kind](stage(1, path), stage(2, path), stage(3, path))
        except (Conflict, ValueError, IndexError) as exc:
            print(f"{path}: needs a person ({exc})", file=sys.stderr)
            failed = True
            continue
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write(merged)
        subprocess.run(["git", "add", "--", path], check=True)
        print(f"{path}: merged row by row")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
