#!/usr/bin/env python3
"""Differencing guard across runs and scenarios of one snapshot (ASM-026).

Rounding and a coarse input grid narrow the leak from comparing many runs of one snapshot but do not close it: two
runs a step apart can still differ by one person, and the difference of two published figures is then that person.
The guard keeps a private log of every figure a run published, with the people behind it (salted hashes, never ids).
Before a new run publishes a figure, it is compared with every logged figure of the same family: if the two groups
differ by 1 to k-1 people, the new figure is held back. A figure built from exactly the same people is fine, so an
identical rerun is unaffected.

  log = QueryLog(store_root, fingerprint(rows), k=5)   # one log per snapshot: <store_root>/guard/<fingerprint>/
  with log.lock():                                      # one run at a time, against the latest log
      held = log.screen(cells)                          # cells: {family: set(ids)}; returns the families to hold back
      log.record("range", params, cells, held)

The log holds hashes only, is bound to the snapshot's fingerprint, and is refused inside any git work tree or a
public/ folder.
"""
import contextlib, fcntl, hashlib, json, os, pathlib, re, secrets, subprocess

LOG = "guard_log.jsonl"
SALT = "guard_salt"
HEADER = "guard.json"
LOCK = "guard.lock"


class GuardError(Exception):
    pass


def fingerprint(rows):
    """A hash of the extract the scenarios run on, so a log is never reused for another snapshot."""
    h = hashlib.sha256()
    for r in sorted(json.dumps(r, sort_keys=True, default=str) for r in rows):
        h.update(r.encode())
        h.update(b"\n")
    return h.hexdigest()


def _private(path):
    p = pathlib.Path(path).resolve()
    if any(part.lower() == "public" for part in p.parts):
        raise GuardError("the guard log may not live under a public/ folder")
    q = p
    while not q.exists():
        q = q.parent
    try:
        r = subprocess.run(["git", "-C", str(q), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True)
    except FileNotFoundError:
        raise GuardError("git is needed to check that the guard log is outside any work tree")
    if r.returncode == 0 and r.stdout.strip() == "true":
        raise GuardError("the guard log may not live inside a git work tree")
    return p


def _mode_ok(p):
    return (p.stat().st_mode & 0o077) == 0


class QueryLog:
    def __init__(self, store_root, fp, k=5):
        if not re.fullmatch(r"[0-9a-f]{64}", fp or ""):
            raise GuardError("the snapshot fingerprint must be a sha256 hex digest")
        self.dir = _private(store_root) / "guard" / fp[:16]
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.dir, 0o700)
        self.k, self.fp = k, fp
        head = self.dir / HEADER
        if head.exists():
            if json.loads(head.read_text()).get("fingerprint") != fp:
                raise GuardError("this guard log belongs to another snapshot")
        else:
            self._write_once(head, json.dumps({"fingerprint": fp}))
        self._salt = self._load_salt()
        self.path = self.dir / LOG
        self.entries = []
        self._reload()

    def _write_once(self, path, text):
        """Write a file whole or not at all: a temporary file linked into place, so a crash or a second process
        never leaves it empty."""
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp)

    def _load_salt(self):
        salt = self.dir / SALT
        if not salt.exists():
            self._write_once(salt, secrets.token_hex(32))
        text = salt.read_text().strip()
        if not re.fullmatch(r"[0-9a-f]{64}", text):
            raise GuardError("the guard salt is damaged; this log can no longer be trusted, start a new snapshot")
        if not _mode_ok(salt):
            raise GuardError("the guard salt is readable by others; it must be mode 0600")
        return text

    def _reload(self):
        self.entries = []
        if self.path.exists():
            if not _mode_ok(self.path):
                raise GuardError("the guard log is readable by others; it must be mode 0600")
            self.entries = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]

    @contextlib.contextmanager
    def lock(self):
        """Hold the log for one run: re-read it, screen, record, release. Two runs never screen against a stale log."""
        fd = os.open(self.dir / LOCK, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._reload()
            yield self
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _h(self, ident):
        return hashlib.sha256(f"{self._salt}:{ident}".encode()).hexdigest()[:24]

    def _hashed(self, cells):
        return {fam: frozenset(self._h(i) for i in ids) for fam, ids in cells.items()}

    def screen(self, cells):
        """Families whose group differs from a logged published group of the same family by 1 to k-1 people."""
        new = self._hashed(cells)
        held = set()
        for e in self.entries:
            for fam, members in e["published"].items():
                if fam in new and 0 < len(new[fam] ^ frozenset(members)) < self.k:
                    held.add(fam)
        return held

    def ever_held(self):
        """Every family held back by an earlier run of this snapshot (ASM-030: a held part stays held)."""
        return {f for e in self.entries for f in e.get("held", [])}

    def published_before(self, family, ids):
        """True when this family was published before with exactly these people: its value is already known."""
        h = frozenset(self._h(i) for i in ids)
        return any(family in e["published"] and frozenset(e["published"][family]) == h for e in self.entries)

    def record(self, kind, params, cells, held):
        h = self._hashed(cells)
        entry = {"kind": kind, "params": params,
                 "published": {f: sorted(m) for f, m in h.items() if f not in held},
                 "held": sorted(held)}
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(entry) + "\n")
        self.entries.append(entry)
