"""Read the tenant timeline's daily snapshots (TH-024, timeline/) as one activity capture (ACT-003).

The daily run writes <store>/daily/snapshots/<stamp>_run<id>/<name>.jsonl.gz, one file per source in
timeline/requests/daily.json. Event sources (sign-ons, user activity, audit trail, business process events) are
merged across every snapshot and de-duplicated, because each run's window overlaps the one before. Configuration
sources (agents, registrations, refresh tokens, adoption items) come from the newest snapshot that has them, and a
refresh token present in an earlier snapshot but gone from the newest becomes a "removed" event on that person's
timeline. Reads the private store only; never fetches.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "timeline"))  # tl.blob reads delta snapshots (TH-031)

# daily.json item name -> capture key that activity/build.py reads
EVENTS = {"sign_ons": "allSystemAccountSignons", "user_activity": "userActivity", "audit_trail": "auditTrail",
          "bp_events": "businessProcessTransactions"}
LATEST = {"agent_definitions": "allAgentDefinitions", "agent_registrations": "allAgentRegistrations",
          "oauth_refresh_tokens": "oAuth20RefreshTokenDataSource", "adoption_items": "allAdoptionItems"}


def _read(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _rows(snap: Path, manifest: dict, name: str) -> list[dict] | None:
    """A source's rows from a snapshot, also when the timeline stored it as a delta (TH-031); None if absent."""
    f = snap / f"{name}.jsonl.gz"
    if f.exists():
        return _read(f)
    it = next((i for i in manifest.get("items", []) if i.get("name") == name and i.get("delta")), None)
    if not it:
        return None
    import tl
    return [json.loads(line) for line in tl.blob(snap, it).decode("utf-8").splitlines() if line.strip()]


def _key(row: dict) -> str:
    return row.get("workdayID") or json.dumps(row, sort_keys=True)


def _token_key(row: dict) -> str:
    d = row.get("oAuth20RefreshToken")
    d = d.get("descriptor") if isinstance(d, dict) else d
    return f"{d}|{row.get('createdMoment')}"


def _stamp(manifest: dict, snap: Path) -> str:
    """ISO time of a snapshot: its manifest's captured_at, else parsed from a <YYYYMMDDTHHMM>_run<id> folder name."""
    if manifest.get("captured_at"):
        return manifest["captured_at"]
    m = re.match(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})", snap.name)
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:00Z" if m else ""


def snapshot_dirs(store: Path) -> list[Path]:
    d = store / "daily" / "snapshots"
    return sorted(p for p in d.iterdir() if p.is_dir() and (p / "manifest.json").exists()) if d.is_dir() else []


def capture_from_store(store: Path) -> dict:
    snaps = snapshot_dirs(Path(store))
    if not snaps:
        raise SystemExit(f"no snapshots under {store}/daily/snapshots")
    cap: dict = {"captured_at": None, "synthetic": True, "snapshots": [s.name for s in snaps], "blocked": {}}
    events: dict[str, dict[str, dict]] = {k: {} for k in EVENTS.values()}
    tokens_by_snap: list[tuple[str, dict[str, dict]]] = []
    for s in snaps:
        manifest = json.loads((s / "manifest.json").read_text())
        cap["captured_at"] = manifest.get("captured_at") or cap["captured_at"]
        if not manifest.get("synthetic"):
            cap["synthetic"] = False  # one real snapshot makes the whole store real
        for name, key in EVENTS.items():
            for r in _rows(s, manifest, name) or []:
                events[key].setdefault(_key(r), r)
        for name, key in LATEST.items():
            rows = _rows(s, manifest, name)
            if rows is not None:
                cap[key] = {"rows": rows, "snapshot": s.name}
                if name == "oauth_refresh_tokens":
                    tokens_by_snap.append((_stamp(manifest, s), {_token_key(r): r for r in rows}))
    for key, rows in events.items():
        if rows:
            cap[key] = {"rows": list(rows.values())}
    revoked, seen = [], {}
    for at, toks in tokens_by_snap:
        for k in list(seen):
            if k not in toks:
                revoked.append({**seen.pop(k), "revoked_seen_at": at})
        seen.update(toks)
    cap["revokedTokens"] = {"rows": revoked}
    present = {it.get("name") for s in snaps for it in json.loads((s / "manifest.json").read_text()).get("items", [])
               if it.get("delta") or (s / f"{it.get('name')}.jsonl.gz").exists()}
    missing = [n for n in list(EVENTS) + list(LATEST) if n not in present]
    for n in missing:
        cap["blocked"][n] = "not in any daily snapshot yet (add it to timeline/requests/daily.json)"
    return cap
