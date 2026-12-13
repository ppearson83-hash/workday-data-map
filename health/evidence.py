#!/usr/bin/env python3
"""Evidence kept to ids, counts, bands, hashes and timestamps; person-level lists at the restricted level (TH-017).

Health checks touch leavers, right to work, bank details and pay. Evidence that copied those values would make
the ledger itself a breach, so:

- `EvidenceWriter.record(fields)` accepts only allow-listed field names, each with its own value shape (a Workday
  id, a count, a band, a hash, a timestamp). Anything else, a name or an IBAN included, raises EvidenceRefused.
- `EvidenceWriter.hash_key(value, kind)` keys bank, tax and worker values with a per-tenant salt (HMAC-SHA256).
  The salt lives in `<store parent>/.keys/<store name>.evidence_salt` (or HEALTH_EVIDENCE_SALT), never inside
  the store, so the ledger and its exports never hold it.
- `EvidenceWriter.person_list(...)` writes a list of worker ids under `<store>/restricted/<run>/<check>.json`
  (mode 0600) with a retention date and returns only `{count, ids_sha256}` for the result and the ledger.
  `read_person_list(..., role="restricted")` is the only way back to the ids (the ASM-019 restricted level).
- `restrict(doc, store)` does that for every result of a snapshot before it is written: the evidence list moves
  to the restricted folder and the result keeps `evidence_count` and `evidence_sha256`. A check whose finding is by
  nature a list of named people becomes a case for the HR owner in the same restricted folder.
- `purge(store, today)` deletes restricted lists past their retention date; counts and hashes in the snapshots
  and the ledger chain stay verifiable because the chain never held the ids.
- `public_view(result)` is what a score page, an explain answer or a one-pager may show: counts only.

    python3 health/evidence.py purge <store> [--today YYYY-MM-DD]
"""

import argparse
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sys

RESTRICTED_ROLE = "restricted"
RETAIN_DAYS = 90
SALT_ENV = "HEALTH_EVIDENCE_SALT"
BANDS = {"none", "low", "medium", "high", "critical", "0", "1-4", "5-9", "10-49", "50-99", "100+"}

WID = re.compile(r"(?:[0-9a-f]{32}|inv-[a-z0-9-]{1,60}|[A-Z]{2,6}-[A-Z0-9]{1,6}-\d{2,4})")
HASH = re.compile(r"(?:h:)?[0-9a-f]{16,64}")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?")

# field name pattern -> value check. A field not matched here is refused, whatever its value.
ALLOWED = [
    (re.compile(r"(?:.+_)?(?:wid|id|check_id|run_id)"), lambda v: isinstance(v, str) and WID.fullmatch(v)),
    (re.compile(r"(?:.+_)?ids"), lambda v: isinstance(v, list) and all(isinstance(x, str) and WID.fullmatch(x) for x in v)),
    (re.compile(r"(?:.+_)?(?:count|population|failing|rows)"), lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0),
    (re.compile(r"(?:.+_)?(?:rate|metric)"), lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),
    (re.compile(r"(?:.+_)?band"), lambda v: isinstance(v, str) and v in BANDS),
    (re.compile(r"(?:.+_)?(?:hash|sha256)"), lambda v: isinstance(v, str) and HASH.fullmatch(v)),
    (re.compile(r"(?:.+_)?hashes"), lambda v: isinstance(v, list) and all(isinstance(x, str) and HASH.fullmatch(x) for x in v)),
    (re.compile(r"(?:.+_)?(?:at|as_of|date|until)"), lambda v: isinstance(v, str) and STAMP.fullmatch(v)),
    (re.compile(r"status"), lambda v: v in ("green", "amber", "red", "error", "skipped", "not_assessable")),
]


class EvidenceRefused(ValueError):
    pass


def check_fields(fields):
    """Raise EvidenceRefused unless every field is on the allow-list with a value of its shape."""
    if not isinstance(fields, dict):
        raise EvidenceRefused("evidence is a mapping of allow-listed fields")
    for name, value in fields.items():
        rule = next((ok for pat, ok in ALLOWED if pat.fullmatch(str(name))), None)
        if rule is None:
            raise EvidenceRefused(f"field {name!r} is not on the evidence allow-list")
        if not rule(value):
            raise EvidenceRefused(f"field {name!r} does not hold an id, count, band, hash or timestamp")
    return fields


def salt_path(store):
    store = os.path.abspath(store)
    return os.path.join(os.path.dirname(store), ".keys", os.path.basename(store) + ".evidence_salt")


def tenant_salt(store, create=True):
    """The tenant's evidence salt, kept beside the store, never in it (so never in the ledger or an export)."""
    if os.environ.get(SALT_ENV):
        return os.environ[SALT_ENV]
    path = salt_path(store)
    try:
        with open(path) as f:
            return f.read().strip()
    except FileNotFoundError:
        if not create:
            raise
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        salt = secrets.token_hex(32)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(salt + "\n")
        return salt


def ids_sha256(ids):
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode()).hexdigest()


def _safe(part):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}", part):
        raise EvidenceRefused(f"bad path part {part!r}")
    return part


class EvidenceWriter:
    def __init__(self, store, salt=None):
        self.store = os.path.abspath(store)
        self._salt = salt or tenant_salt(self.store)

    def record(self, fields):
        return dict(check_fields(fields))

    def hash_key(self, value, kind):
        """Salted key for a bank, tax or worker value: equal values match within this tenant and nowhere else."""
        msg = f"{kind}:{str(value).strip()}".encode()
        return "h:" + hmac.new(self._salt.encode(), msg, hashlib.sha256).hexdigest()[:32]

    def person_list(self, run_id, check_id, ids, today=None, retain_days=RETAIN_DAYS, case_for=None):
        """Write a person-level list at the restricted level; return the counts-and-hash stub for the result."""
        ids = sorted(set(ids))
        for x in ids:
            if not isinstance(x, str) or not (WID.fullmatch(x) or HASH.fullmatch(x)):
                raise EvidenceRefused("a person list holds ids or hashes only")
        day = dt.date.fromisoformat(today) if today else dt.date.today()
        folder = os.path.join(self.store, "restricted", _safe(run_id))
        os.makedirs(folder, mode=0o700, exist_ok=True)
        body = {"run_id": run_id, "check_id": check_id, "level": RESTRICTED_ROLE, "ids": ids,
                "retain_until": (day + dt.timedelta(days=retain_days)).isoformat()}
        if case_for:
            body["case"] = {"owner_role": case_for, "opened": day.isoformat()}
        path = os.path.join(folder, _safe(check_id) + ".json")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w") as f:
            json.dump(body, f, sort_keys=True)
        return {"evidence_count": len(ids), "evidence_sha256": ids_sha256(ids)}


def read_person_list(store, run_id, check_id, role):
    if role != RESTRICTED_ROLE:
        raise PermissionError("worker id lists are readable only at the restricted level (ASM-019)")
    with open(os.path.join(os.path.abspath(store), "restricted", _safe(run_id), _safe(check_id) + ".json")) as f:
        return json.load(f)


def cases(store, role):
    """Open cases for the HR owner: restricted findings that are by nature lists of named people."""
    if role != RESTRICTED_ROLE:
        raise PermissionError("cases are delivered at the restricted level only")
    out = []
    root = os.path.join(os.path.abspath(store), "restricted")
    for run in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        for name in sorted(os.listdir(os.path.join(root, run))):
            with open(os.path.join(root, run, name)) as f:
                body = json.load(f)
            if body.get("case"):
                out.append({"run_id": run, "check_id": body["check_id"], "count": len(body["ids"]), **body["case"]})
    return out


def restrict(doc, store, today=None, people_checks=(), salt=None):
    """Move every result's evidence list to the restricted folder; the result keeps the count and the hash.

    Ids are re-keyed with the tenant salt first, so a list read back is meaningless outside this tenant.
    `people_checks` names checks whose finding is a list of named people: those open a case for the HR owner."""
    w = EvidenceWriter(store, salt)
    run_id = doc["snapshot"]["run_id"]
    for cid, r in doc["snapshot"]["results"].items():
        ev = r.pop("evidence", None)
        if not ev:
            continue
        keyed = [w.hash_key(x, "worker")[2:] for x in ev]
        r.update(w.person_list(run_id, cid, keyed, today, case_for="hr_owner" if cid in people_checks else None))
    return doc


def public_view(result):
    """What a score page, an explain answer or a one-pager may show of a result: no id list, only its count."""
    out = {k: v for k, v in result.items() if k not in ("evidence", "evidence_detail", "ids")}
    if result.get("evidence"):
        out["evidence_count"] = len(result["evidence"])
    return out


def purge(store, today=None):
    """Delete restricted lists past their retention date. Returns the paths removed."""
    day = (dt.date.fromisoformat(today) if today else dt.date.today()).isoformat()
    gone, root = [], os.path.join(os.path.abspath(store), "restricted")
    for run in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        folder = os.path.join(root, run)
        for name in sorted(os.listdir(folder)):
            p = os.path.join(folder, name)
            with open(p) as f:
                until = json.load(f).get("retain_until", "")
            if until and until < day:
                os.remove(p)
                gone.append(p)
        if not os.listdir(folder):
            shutil.rmtree(folder)
    return gone


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("purge"); p.add_argument("store"); p.add_argument("--today")
    args = ap.parse_args(argv)
    gone = purge(args.store, args.today)
    print(f"purged {len(gone)} restricted list(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
