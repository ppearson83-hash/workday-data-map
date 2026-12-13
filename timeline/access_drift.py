#!/usr/bin/env python3
"""Who-can-see drift (TH-027): which security groups gained or lost view or modify access to each domain, day by day,
and who could see a domain on a given day. Private store only (SEC-003): it reads the daily snapshots that
`tl.py ingest` placed under <store>/daily/snapshots, never the tenant, and writes <store>/daily/access_drift.json.

usage: python3 timeline/access_drift.py drift <store>
       python3 timeline/access_drift.py who-can-see <store> <domain> [--as-of YYYY-MM-DD]

- Grants come from the domain security policy source (`domain_security_policies`): view = view-only, get-only,
  modify and put groups (modify implies view); modify = modify and put groups. A group is named by its descriptor.
- Each pair of consecutive snapshots gives, per domain, the groups that gained or lost view and modify. A pair where
  the source failed in either snapshot is `not_compared`, never "no change".
- Accounts: the daily snapshots hold no group membership list, so drift is per group. `reach` adds the groups'
  membership counts from `all_security_groups` (an estimate of how many accounts gained or lost the access); an
  account-level answer needs a membership source in the daily request first.
- who-can-see answers from the newest snapshot captured on or before the as-of day (UTC) whose policy source is ok,
  and names that snapshot. The public who_can_see tool (mcp/server.js) stays catalogue-only: a tenant's grants are
  tenant data and never reach the public site.
Stdlib only.
"""
import argparse, datetime as dt, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tl  # noqa: E402

SCHEMA = "access-drift/1"
POLICIES = "domain_security_policies"
GROUPS = "all_security_groups"
VIEW_FIELDS = ("view_OnlySecurityGroups", "get_OnlySecurityGroups", "modifySecurityGroups", "putSecurityGroups")
MODIFY_FIELDS = ("modifySecurityGroups", "putSecurityGroups")
DOMAIN_FIELDS = ("domain", "domainSecurityPolicy", "domainName", "displayID")


def _name(v):
    if isinstance(v, dict):
        return str(v.get("descriptor") or v.get("id") or "")
    return str(v or "")


def _names(row, fields):
    out = set()
    for f in fields:
        v = row.get(f)
        for g in (v if isinstance(v, list) else [v] if v else []):
            n = _name(g)
            if n and not n.startswith("h:"):
                out.add(n)
    return out


def _domain(row):
    for f in DOMAIN_FIELDS:
        n = _name(row.get(f))
        if n:
            return n
    return str(row.get("workdayID"))


def _item(manifest, name):
    return next((it for it in manifest["items"] if it["name"] == name), None)


def _ok(it):
    return bool(it) and it.get("status") == "ok" and bool(it.get("file"))


def grants(snap: Path) -> dict | None:
    """{domain: {"view": [groups], "modify": [groups]}} from one snapshot, or None when the policy source is not ok."""
    m = json.loads((snap / "manifest.json").read_text())
    it = _item(m, POLICIES)
    if not _ok(it):
        return None
    out = {}
    for row in tl.load(snap, it).values():
        d = out.setdefault(_domain(row), {"view": set(), "modify": set()})
        d["view"] |= _names(row, VIEW_FIELDS)
        d["modify"] |= _names(row, MODIFY_FIELDS)
    return {d: {k: sorted(v) for k, v in g.items()} for d, g in sorted(out.items())}


def members(snap: Path) -> dict:
    """{group: membership count} from all_security_groups, where the snapshot has it."""
    m = json.loads((snap / "manifest.json").read_text())
    it = _item(m, GROUPS)
    if not _ok(it):
        return {}
    out = {}
    for row in tl.load(snap, it).values():
        n = _name(row.get("securityGroup")) or str(row.get("displayID") or "")
        c = row.get("membershipCount", row.get("members"))
        try:
            out[n] = int(c)
        except (TypeError, ValueError):
            continue
    return out


def compare(old: dict, new: dict, counts: dict | None = None) -> dict:
    """Per domain, the groups that gained or lost view and modify between two grant maps."""
    out = {}
    for d in sorted(old.keys() | new.keys()):
        a, b = old.get(d, {"view": [], "modify": []}), new.get(d, {"view": [], "modify": []})
        row = {}
        for k in ("view", "modify"):
            gained, lost = sorted(set(b[k]) - set(a[k])), sorted(set(a[k]) - set(b[k]))
            if gained:
                row[f"{k}_gained"] = gained
            if lost:
                row[f"{k}_lost"] = lost
        if row:
            if counts:
                row["reach"] = {k: sum(counts.get(g, 0) for g in v) for k, v in row.items()}
            out[d] = row
    return out


def drift(store: Path) -> dict:
    snaps = tl.snapshots(store)
    res = {"schema": SCHEMA, "built_at": tl.iso(tl.now_utc()), "pairs": []}
    prev, prev_g = None, None
    for s in snaps:
        if json.loads((s / "manifest.json").read_text()).get("frequency", "daily") != "daily":
            continue  # TH-031: hourly runs read event sources only, never the policies
        g = grants(s)
        if prev is not None:
            at = json.loads((s / "manifest.json").read_text())["captured_at"]
            if g is None or prev_g is None:
                res["pairs"].append({"from": prev.name, "to": s.name, "at": at, "status": "not_compared",
                                     "why": f"{POLICIES} missing or failed in one of the two snapshots"})
            else:
                res["pairs"].append({"from": prev.name, "to": s.name, "at": at, "status": "ok",
                                     "domains": compare(prev_g, g, members(s))})
        if g is not None:  # compare with the last good snapshot, as the ledger does after a failed day
            prev, prev_g = s, g
        elif prev is None:
            prev = s
    out = store / "daily" / "access_drift.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, ensure_ascii=False))
    return res


def who_can_see(store: Path, domain: str, as_of: str | None = None) -> dict:
    """Groups with view and modify on `domain` from the newest good snapshot captured on or before as_of (UTC day)."""
    day = dt.date.fromisoformat(as_of) if as_of else tl.now_utc().date()
    for s in reversed(tl.snapshots(store)):
        m = json.loads((s / "manifest.json").read_text())
        if dt.date.fromisoformat(m["captured_at"][:10]) > day:
            continue
        g = grants(s)
        if g is None:
            continue
        if domain not in g:
            raise KeyError(f"no domain {domain!r} in snapshot {s.name}")
        return {"domain": domain, "as_of": day.isoformat(), "snapshot": s.name, "captured_at": m["captured_at"], **g[domain]}
    raise LookupError(f"no snapshot with {POLICIES} on or before {day.isoformat()}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("drift").add_argument("store")
    w = sub.add_parser("who-can-see")
    w.add_argument("store"); w.add_argument("domain"); w.add_argument("--as-of")
    a = ap.parse_args(argv)
    if a.cmd == "drift":
        r = drift(Path(a.store))
        print(f"{len(r['pairs'])} pairs, {sum(len(p.get('domains', {})) for p in r['pairs'])} domain changes")
    else:
        print(json.dumps(who_can_see(Path(a.store), a.domain, a.as_of), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
