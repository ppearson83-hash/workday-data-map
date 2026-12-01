"""Re-copy the knowledge base masters into the pinned snapshot and show what changed.

    python3 -m kb.refresh                 # refresh all three (hr, psa, finance)
    python3 -m kb.refresh hr psa          # just these
    python3 -m kb.refresh --check         # compare only; exit 1 if a master differs from the snapshot

For each KB: copies every master file except the excluded ones (kb.snapshot.excluded:
source/, scripts/, tenant data) into kb/snapshot/<kb>/, removes snapshot files the
master no longer has, regenerates kb/snapshot/<kb>/kb_manifest.json from
kb/config/<kb>.json, and rewrites kb/snapshot/SNAPSHOT.json (the hash list).
Then rerun pipeline/run.sh and the validator, and commit the lot in one pull request
so the diff is reviewed."""
import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

from kb import gen_manifest, snapshot

csv.field_size_limit(sys.maxsize)


def master_files(kb):
    m = snapshot.MASTERS[kb]
    if not m.is_dir():
        raise SystemExit(f"{kb}: master folder {m} not found (only kb.refresh needs it; run it where the project files are mounted)")
    allf = [p for p in snapshot.files_on_disk(m) if p != "kb_manifest.json"]
    return [p for p in allf if not snapshot.excluded(p)], [p for p in allf if snapshot.excluded(p)]


def rows(p: Path):
    if p.suffix != ".csv":
        return None
    with open(p, newline="") as f:
        return max(sum(1 for _ in csv.reader(f)) - 1, 0)


def diff(kb, keep):
    """(added, removed, changed) between the master files to keep and the snapshot."""
    m, d = snapshot.MASTERS[kb], snapshot.kb_dir(kb)
    have = set(snapshot.files_on_disk(d)) - {"kb_manifest.json"} if d.is_dir() else set()
    added = sorted(set(keep) - have)
    removed = sorted(have - set(keep))
    changed = sorted(p for p in set(keep) & have if snapshot.sha256(m / p) != snapshot.sha256(d / p))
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
        d = snapshot.kb_dir(kb)
        hl[kb] = {
            "snapshot_sha256": snapshot.tree_sha(d),
            "manifest_sha256": snapshot.sha256(d / "kb_manifest.json"),
            "excluded_from_master": master_files(kb)[1],
            "files": {p: snapshot.sha256(d / p) for p in snapshot.files_on_disk(d) if p != "kb_manifest.json"},
        }
    hl = dict(sorted(hl.items()))
    snapshot.HASH_LIST.write_text(json.dumps(hl, indent=1) + "\n")


def refresh(kb):
    keep, _ = master_files(kb)
    m, d = snapshot.MASTERS[kb], snapshot.kb_dir(kb)
    d.mkdir(parents=True, exist_ok=True)
    for p in set(snapshot.files_on_disk(d)) - set(keep) - {"kb_manifest.json"}:
        (d / p).unlink()
    for p in keep:
        (d / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(m / p, d / p)
    for sub in sorted((x for x in d.rglob("*") if x.is_dir()), reverse=True):
        if not any(sub.iterdir()):
            sub.rmdir()
    man = gen_manifest.generate(snapshot.config_path(kb), d)
    snapshot.manifest_path(kb).write_text(json.dumps(man, indent=1, ensure_ascii=False) + "\n")


def check_hash_list(kb):
    """Problems between the committed hash list and the master folder."""
    keep, _ = master_files(kb)
    entry = snapshot.hash_list().get(kb, {}).get("files", {})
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
