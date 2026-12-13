"""Re-copy the knowledge base masters into the pinned snapshot and show what changed.

    python3 -m kb.refresh                 # refresh all three (hr, psa, finance)
    python3 -m kb.refresh hr psa          # just these
    python3 -m kb.refresh --check         # compare only; exit 1 if a master differs from the snapshot

For each KB: copies every master file except the excluded ones (kb.snapshot.excluded:
source/, scripts/, tenant data) into kb/snapshot/<kb>/, dropping tenant_* CSV columns and
the demo tenant's name from text (kb.snapshot.REDACT_*), rewriting catalog column descriptions in our own
words (kb.descriptions, MAP-033), removes snapshot files the
master no longer has, regenerates kb/snapshot/<kb>/kb_manifest.json from
kb/config/<kb>.json, and rewrites kb/snapshot/SNAPSHOT.json (the hash list).
Then rerun pipeline/run.sh and the validator, and commit the lot in one pull request
so the diff is reviewed."""
import argparse
import csv
import json
import io
import re
import sys
from pathlib import Path

from kb import descriptions, gen_manifest, snapshot

csv.field_size_limit(sys.maxsize)


def master_files(kb):
    m = snapshot.MASTERS[kb]
    if not m.is_dir():
        raise SystemExit(f"{kb}: master folder {m} not found (only kb.refresh needs it; run it where the project files are mounted)")
    allf = [p for p in snapshot.files_on_disk(m) if p != "kb_manifest.json"]
    return [p for p in allf if not snapshot.excluded(p, kb)], [p for p in allf if snapshot.excluded(p, kb)]


def rows(p: Path):
    if p.suffix != ".csv":
        return None
    with open(p, newline="") as f:
        return max(sum(1 for _ in csv.reader(f)) - 1, 0)


def _strip_keys(obj, removed):
    """Drop tenant_* keys from nested dicts. Returns the cleaned object."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(k, str) and k.startswith(snapshot.REDACT_COLUMN_PREFIXES):
                removed.add(k)
            else:
                out[k] = _strip_keys(v, removed)
        return out
    if isinstance(obj, list):
        return [_strip_keys(v, removed) for v in obj]
    return obj


def _clean_cell(v, keys):
    """A CSV cell holding a JSON object: drop tenant_* keys inside it."""
    if not (v.startswith("{") and "tenant_" in v):
        return v
    try:
        obj = json.loads(v)
    except ValueError:
        return v
    found = set()
    obj = _strip_keys(obj, found)
    if not found:
        return v
    keys |= found
    return json.dumps(obj, ensure_ascii=False)


def redact(rel: str, raw: bytes, kb: str = None):
    """(bytes to put in the snapshot, list of what was removed) for one master file.
    Drops tenant_* CSV columns, tenant_* keys inside JSON (files and JSON cells),
    rows whose source is a tenant read (snapshot.REDACT_ROWS), and tenant names in text."""
    removed = []
    if rel.endswith(".csv"):
        text = raw.decode("utf-8")
        rows = list(csv.reader(io.StringIO(text, newline="")))
        if not rows:
            return raw, removed
        head = rows[0]
        named = snapshot.REDACT_COLUMNS.get((kb, rel), ())
        drop = [i for i, c in enumerate(head) if c.startswith(snapshot.REDACT_COLUMN_PREFIXES) or c in named]
        rule = snapshot.REDACT_ROWS.get(kb)
        src = head.index(rule[0]) if rule and rule[0] in head else None
        keys, body, n_rows, n_blank = set(), [], 0, 0
        si = head.index("source") if "source" in head else None
        gcols = [i for i, c in enumerate(head) if c in snapshot.GROUP_COLUMNS]
        for r in rows[1:]:
            if src is not None and src < len(r) and r[src] == rule[1]:
                n_rows += 1
                continue
            r = [_clean_cell(v, keys) for v in r]
            if si is not None and si < len(r) and r[si].startswith("tenant") and any(r[i] for i in gcols if i < len(r)):
                r = ["" if i in gcols else v for i, v in enumerate(r)]
                n_blank += 1
            body.append(r)
        if drop or keys or n_rows or n_blank:
            removed = [f"column {head[i]}" for i in drop]
            removed += [f"{n_rows} rows with {rule[0]}={rule[1]}"] if n_rows else []
            removed += [f"key {k} in JSON cells" for k in sorted(keys)]
            removed += [f"groups blanked on {n_blank} source=tenant rows"] if n_blank else []
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\r\n" if "\r\n" in text[:4096] else "\n")
            for r in [head] + body:
                w.writerow([v for i, v in enumerate(r) if i not in drop])
            raw = buf.getvalue().encode("utf-8")
    elif rel.endswith((".md", ".json", ".sql", ".txt")):
        text = raw.decode("utf-8")
        if rel.endswith(".json") and '"tenant_' in text:
            found = set()
            obj = _strip_keys(json.loads(text), found)
            if found:
                removed += [f"key {k}" for k in sorted(found)]
                text = json.dumps(obj, indent=1, ensure_ascii=False) + "\n"
        for pat, repl in snapshot.REDACT_TEXT:
            text, n = re.subn(pat, repl, text)
            if n:
                removed.append(f"{n} tenant name(s) in text")
        raw = text.encode("utf-8")
    return raw, removed


def copied(kb, rel):
    """(bytes, notes) for one master file as the snapshot holds it: tenant values redacted, and catalog
    descriptions rewritten in our own words (kb.descriptions, MAP-033)."""
    raw, removed = redact(rel, (snapshot.MASTERS[kb] / rel).read_bytes(), kb)
    raw, notes = descriptions.rewrite(kb, rel, raw, lambda r: redact(r, (snapshot.MASTERS[kb] / r).read_bytes(), kb)[0])
    return raw, removed + notes


def diff(kb, keep):
    """(added, removed, changed) between the master files to keep (after redaction) and the snapshot."""
    d = snapshot.kb_dir(kb)
    have = set(snapshot.files_on_disk(d)) - {"kb_manifest.json"} if d.is_dir() else set()
    added = sorted(set(keep) - have)
    removed = sorted(have - set(keep))
    changed = sorted(p for p in set(keep) & have if copied(kb, p)[0] != (d / p).read_bytes())
    return added, removed, changed


def describe(kb, added, removed, changed, skipped):
    m, d = snapshot.MASTERS[kb], snapshot.kb_dir(kb)
    out = [f"{kb}: {len(added)} added, {len(removed)} removed, {len(changed)} changed, {len(skipped)} master files excluded"]
    for p in added:
        r = rows(m / p)
        out.append(f"  + {p}" + (f" ({r} rows)" if r is not None else ""))
    for p in removed:
        out.append(f"  - {p}")
    for p in changed:
        a, b = rows(d / p), rows(m / p)
        out.append(f"  ~ {p}" + (f" ({a} -> {b} rows)" if a is not None else ""))
    return "\n".join(out)


def write_hash_list(kbs):
    hl = snapshot.hash_list() if snapshot.HASH_LIST.exists() else {}
    for kb in kbs:
        d, m = snapshot.kb_dir(kb), snapshot.MASTERS[kb]
        files = {}
        for p in snapshot.files_on_disk(d):
            if p == "kb_manifest.json":
                continue
            e = {"master_sha256": snapshot.sha256(m / p), "sha256": snapshot.sha256(d / p)}
            red = copied(kb, p)[1]
            if red:
                e["redacted"] = red
            files[p] = e
        hl[kb] = {
            "snapshot_sha256": snapshot.tree_sha(d),
            "manifest_sha256": snapshot.sha256(d / "kb_manifest.json"),
            "excluded_from_master": master_files(kb)[1],
            "files": files,
        }
    hl = dict(sorted(hl.items()))
    snapshot.HASH_LIST.write_text(json.dumps(hl, indent=1) + "\n")


def refresh(kb):
    keep, _ = master_files(kb)
    # Guard against an empty or half-synced master wiping the snapshot.
    if not (snapshot.MASTERS[kb] / "kb_manifest.json").is_file() or not keep:
        raise SystemExit(f"{kb}: master has no kb_manifest.json or no files to copy; refusing to refresh")
    have = set(snapshot.files_on_disk(snapshot.kb_dir(kb))) - {"kb_manifest.json"} if snapshot.kb_dir(kb).is_dir() else set()
    gone = have - set(keep)
    if have and len(gone) > len(have) // 2:
        raise SystemExit(f"{kb}: master is missing {len(gone)} of {len(have)} snapshot files; refusing to refresh "
                         "(check the master, then delete the files from the snapshot by hand if intended)")
    m, d = snapshot.MASTERS[kb], snapshot.kb_dir(kb)
    d.mkdir(parents=True, exist_ok=True)
    for p in set(snapshot.files_on_disk(d)) - set(keep) - {"kb_manifest.json"}:
        (d / p).unlink()
    for p in keep:
        (d / p).parent.mkdir(parents=True, exist_ok=True)
        (d / p).write_bytes(copied(kb, p)[0])
    for sub in sorted((x for x in d.rglob("*") if x.is_dir()), reverse=True):
        if not any(sub.iterdir()):
            sub.rmdir()
    man = gen_manifest.generate(snapshot.config_path(kb), d)
    snapshot.manifest_path(kb).write_text(json.dumps(man, indent=1, ensure_ascii=False) + "\n")


def check_hash_list(kb):
    """Problems between the committed hash list and the master folder."""
    keep, _ = master_files(kb)
    entry = {p: e["master_sha256"] for p, e in snapshot.hash_list().get(kb, {}).get("files", {}).items()}
    m = snapshot.MASTERS[kb]
    master = {p: snapshot.sha256(m / p) for p in keep}
    return [f"{kb}/{p}: hash list and master differ" for p in sorted(set(master) | set(entry))
            if master.get(p) != entry.get(p)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("kbs", nargs="*", default=list(snapshot.KBS))
    ap.add_argument("--check", action="store_true", help="report differences only, exit 1 if any")
    a = ap.parse_args(argv)
    dirty = False
    for kb in a.kbs:
        keep, skipped = master_files(kb)
        added, removed, changed = diff(kb, keep)
        print(describe(kb, added, removed, changed, skipped))
        if a.check:
            bad = check_hash_list(kb) if snapshot.HASH_LIST.exists() else ["SNAPSHOT.json missing"]
            for b in bad:
                print("  hash list:", b)
            dirty |= bool(added or removed or changed or bad)
        else:
            refresh(kb)
    if not a.check:
        write_hash_list(a.kbs)
        print(f"wrote {snapshot.HASH_LIST.relative_to(snapshot.REPO)}; now run pipeline/run.sh and "
              "python3 -m kb.validate --all --report-dir kb/reports, then commit")
    return 1 if dirty else 0


if __name__ == "__main__":
    sys.exit(main())
