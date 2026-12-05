#!/usr/bin/env python3
"""Read-only SHA-256 checkpoints for existing tenant health snapshot JSON files."""

import argparse
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path

GENESIS = "0" * 64
SHA256 = re.compile(r"[0-9a-f]{64}")
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("repeated JSON key")
        obj[key] = value
    return obj


def _read_run(path):
    with path.open(encoding="utf-8") as source:
        document = json.load(source, object_pairs_hook=_unique_keys)
    if not isinstance(document, dict):
        raise ValueError("expected a health snapshot document")
    snapshot = document.get("snapshot")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("results"), dict):
        raise ValueError("snapshot results are missing")
    run_id = snapshot.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise ValueError("run id is missing or malformed")
    if not isinstance(document.get("score"), dict):
        raise ValueError("score is missing")
    return run_id, document


def _link(previous, document):
    payload = {"previous_sha256": previous, "document": document}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def checkpoints(paths, expected=None):
    """Yield (run id, digest) in append order, stopping at the first invalid run."""
    if expected is not None and (len(expected) != len(paths) or
                                 any(not SHA256.fullmatch(digest) for digest in expected)):
        raise ValueError("supply one lowercase SHA-256 checkpoint per snapshot")
    previous = GENESIS
    seen = set()
    for index, path in enumerate(paths):
        try:
            run_id, document = _read_run(path)
            digest = _link(previous, document)
        except (OSError, ValueError) as error:
            raise ValueError(f"snapshot {index + 1}: cannot hash snapshot") from error
        if run_id in seen:
            raise ValueError(f"{run_id}: repeated run id")
        if expected is not None and not hmac.compare_digest(digest, expected[index]):
            raise ValueError(f"{run_id}: checkpoint mismatch")
        seen.add(run_id)
        previous = digest
        yield run_id, digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", type=Path, nargs="+", help="snapshot JSON files in append order")
    parser.add_argument("--expect", action="append", metavar="SHA256",
                        help="verify against an independently retained digest, repeated in append order")
    args = parser.parse_args(argv)
    try:
        for run_id, digest in checkpoints(args.snapshots, args.expect):
            print(f"{run_id} {digest}")
    except ValueError as error:
        print(f"snapshot proof: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
