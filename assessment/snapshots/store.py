#!/usr/bin/env python3
"""Private snapshot store for tenant extracts and findings (ASM-005).

Tenant data never goes in this repository or the public site (SEC-003). This store keeps it in a folder you
choose outside both, readable only by you, with a retention period, a delete command and frozen snapshots whose
content hash is checked on every read.

  WDMAP_SNAPSHOT_DIR=~/wdmap-private python assessment/snapshots/store.py put NAME FILE... [--days 400] [--freeze]
  store.py list | show ID | verify ID | read ID FILE | freeze ID | delete ID [--force] | purge [--dry-run]

Layout: <root>/<id>/snapshot.json plus the files. Folders are 0700 and files 0600. A snapshot.json carries the
marker below, which pipeline/scan_public.py rejects, so a snapshot copied into public/ fails the build.
"""
import argparse, datetime, hashlib, json, os, pathlib, re, shutil, stat, subprocess, sys

MARKER = "wdmap-private-snapshot"
REPO = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_DAYS = 400  # a reporting year plus the filing window; set per snapshot with --days


class StoreError(Exception):
    pass


def _today():
    return datetime.date.fromisoformat(os.environ.get("WDMAP_TODAY") or datetime.date.today().isoformat())


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def root(path=None):
    """The store folder: must be set, must be outside this repository and any git work tree or public/ folder."""
    raw = path or os.environ.get("WDMAP_SNAPSHOT_DIR")
    if not raw:
        raise StoreError("set WDMAP_SNAPSHOT_DIR to a private folder outside the repository")
    r = pathlib.Path(raw).expanduser().resolve()
    if _inside(r, REPO) or _inside(REPO, r):
        raise StoreError(f"{r} overlaps the repository; snapshots must live outside it")
    if "public" in r.parts:
        raise StoreError(f"{r} is under a public/ folder")
    probe = r if r.exists() else r.parent
    while not probe.exists():
        probe = probe.parent
    try:
        top = subprocess.run(["git", "-C", str(probe), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if top.returncode == 0 and top.stdout.strip():
            raise StoreError(f"{r} is inside a git work tree ({top.stdout.strip()}); pick a folder git does not track")
    except FileNotFoundError:
        pass  # no git on this machine: nothing can commit it either
    r.mkdir(parents=True, exist_ok=True)
    os.chmod(r, 0o700)
    return r


def _meta_path(r, sid):
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", sid):
        raise StoreError(f"bad snapshot id {sid!r}")
    return r / sid / "snapshot.json"


def load(r, sid):
    p = _meta_path(r, sid)
    if not p.exists():
        raise StoreError(f"no snapshot {sid}")
    m = json.loads(p.read_text(encoding="utf-8"))
    if m.get("marker") != MARKER:
        raise StoreError(f"{sid} is not a snapshot")
    return m


def _save(r, m):
    p = _meta_path(r, m["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(p)


def _manifest_hash(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def put(r, name, paths, days=DEFAULT_DAYS, freeze_now=False, note=""):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "snapshot"
    sid = f"{_today().isoformat()}-{slug}"
    n = 1
    while (r / sid).exists():
        n += 1
        sid = f"{_today().isoformat()}-{slug}-{n}"
    d = r / sid
    d.mkdir(mode=0o700)
    files = {}
    try:
        for src in map(pathlib.Path, paths):
            if not src.is_file():
                raise StoreError(f"{src} is not a file")
            if src.name in files or src.name == "snapshot.json":
                raise StoreError(f"two files named {src.name}")
            dst = d / src.name
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o600)
            files[src.name] = _sha(dst)
    except Exception:
        shutil.rmtree(d)
        raise
    m = {"marker": MARKER, "id": sid, "name": name, "note": note, "created": _today().isoformat(),
         "expires": (_today() + datetime.timedelta(days=days)).isoformat(), "files": files, "frozen": None}
    _save(r, m)
    return freeze(r, sid) if freeze_now else m


def verify(r, sid):
    """Re-hash every file. Returns a list of problems; empty means the snapshot is intact."""
    m = load(r, sid)
    d, probs = r / sid, []
    for f, h in m["files"].items():
        p = d / f
        if not p.exists():
            probs.append(f"{f} is missing")
        elif _sha(p) != h:
            probs.append(f"{f} has changed since it was stored")
    extra = {x.name for x in d.iterdir()} - set(m["files"]) - {"snapshot.json"}
    probs += [f"{x} was added after the snapshot was stored" for x in sorted(extra)]
    if m["frozen"] and _manifest_hash(m["files"]) != m["frozen"]["manifest_sha256"]:
        probs.append("the file list no longer matches the hash recorded when it was frozen")
    return probs


def freeze(r, sid):
    m = load(r, sid)
    if m["frozen"]:
        return m
    probs = verify(r, sid)
    if probs:
        raise StoreError("cannot freeze: " + "; ".join(probs))
    m["frozen"] = {"on": _today().isoformat(), "manifest_sha256": _manifest_hash(m["files"])}
    for f in m["files"]:
        os.chmod(r / sid / f, 0o400)
    _save(r, m)
    return m


def read(r, sid, name):
    """Read one file. A frozen snapshot is verified first, so a filed figure is only ever rebuilt from the bytes
    that were frozen."""
    m = load(r, sid)
    if name not in m["files"]:
        raise StoreError(f"{sid} has no file {name}")
    if m["frozen"]:
        probs = verify(r, sid)
        if probs:
            raise StoreError("frozen snapshot failed verification: " + "; ".join(probs))
    data = (r / sid / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != m["files"][name]:
        raise StoreError(f"{name} has changed since it was stored")
    return data


def delete(r, sid, force=False):
    m = load(r, sid)
    if m["frozen"] and not force and _today().isoformat() < m["expires"]:
        raise StoreError(f"{sid} is frozen until {m['expires']}; pass --force to delete it early")
    d = r / sid
    for p in d.iterdir():
        os.chmod(p, stat.S_IWUSR | stat.S_IRUSR)
    shutil.rmtree(d)
    return sid


def snapshots(r):
    out = []
    for d in sorted(r.iterdir()):
        if (d / "snapshot.json").exists():
            try:
                out.append(load(r, d.name))
            except (StoreError, ValueError):
                continue
    return out


def purge(r, dry_run=False):
    """Delete every snapshot past its retention date, frozen ones included."""
    gone = [m["id"] for m in snapshots(r) if m["expires"] <= _today().isoformat()]
    if not dry_run:
        for sid in gone:
            delete(r, sid, force=True)
    return gone


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="store folder (default: $WDMAP_SNAPSHOT_DIR)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("put"); p.add_argument("name"); p.add_argument("files", nargs="+")
    p.add_argument("--days", type=int, default=DEFAULT_DAYS); p.add_argument("--freeze", action="store_true")
    p.add_argument("--note", default="")
    sub.add_parser("list")
    for c in ("show", "verify", "freeze"):
        sub.add_parser(c).add_argument("id")
    p = sub.add_parser("read"); p.add_argument("id"); p.add_argument("file")
    p = sub.add_parser("delete"); p.add_argument("id"); p.add_argument("--force", action="store_true")
    sub.add_parser("purge").add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        r = root(a.root)
        if a.cmd == "put":
            m = put(r, a.name, a.files, a.days, a.freeze, a.note)
            print(m["id"])
        elif a.cmd == "list":
            for m in snapshots(r):
                print(f"{m['id']}\texpires {m['expires']}\t{'frozen' if m['frozen'] else 'open'}\t{len(m['files'])} files")
        elif a.cmd == "show":
            print(json.dumps(load(r, a.id), indent=1))
        elif a.cmd == "verify":
            probs = verify(r, a.id)
            print("\n".join(probs) or "intact")
            return 1 if probs else 0
        elif a.cmd == "freeze":
            print(freeze(r, a.id)["frozen"]["manifest_sha256"])
        elif a.cmd == "read":
            sys.stdout.buffer.write(read(r, a.id, a.file))
        elif a.cmd == "delete":
            print("deleted", delete(r, a.id, a.force))
        elif a.cmd == "purge":
            for sid in purge(r, a.dry_run):
                print(("would delete " if a.dry_run else "deleted ") + sid)
    except StoreError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
