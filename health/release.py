"""Health checks at each Workday release (TH-015). Stdlib only; used by timeline/health_trend.py on the daily snapshots.

- **Release id.** Every daily snapshot records the tenant's Workday service version on its configuration rows
  (`currentOMSVersion`). `service_version()` reads it (the most common value over the full-mode sources); a run whose
  version differs from the last good run's is a **release run**, tagged `<environment>:<version>` (environment
  `production` unless the snapshot manifest says `preview`), and is its own point on the trend. The first run of a
  store is a release run too: it is the first time that release is seen.
- **Release-only checks.** Checks whose catalogue frequency is "at each Workday release" (deprecated fields, Tenant
  Analyzer, version drift) take their result from release runs only. A run between releases carries the last release
  run's result for them (marked `carried_from`), so they neither move the score day to day nor drop out of coverage.
- **A failed run** (scoring raised, no source readable, or more than half the snapshot's sources failed) is recorded
  as `run_status: "error"` with the previous score left in place (`carried_from`), never as a lower score.
- **Release diff.** For each release run after the first, the checks whose status changed between the last run before
  the release and the release run itself.
"""
import collections, gzip, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RELEASE_FREQUENCY = "at each workday release"
VERSION_FIELD = "currentOMSVersion"
FAILED_SHARE = 0.5
ROWS_READ = 200  # rows looked at per source: the version is on every configuration row


def release_only(catalogue=None):
    """Ids of the checks that run on the release trigger only."""
    if catalogue is None:
        with open(os.path.join(ROOT, "backlog", "health", "checks.json"), encoding="utf-8") as f:
            catalogue = json.load(f)
    return sorted(c["id"] for c in catalogue["checks"] if str(c.get("frequency", "")).strip().lower() == RELEASE_FREQUENCY)


def _first_lines(snap_dir, it, limit):
    """The first rows of a snapshot source, also when the timeline stored it as a delta against its week's base
    (TH-031: the file is then gone and tl.blob rebuilds it)."""
    path = os.path.join(snap_dir, it["file"])
    if os.path.exists(path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return [line for _, line in zip(range(limit), f)]
    if not it.get("delta"):
        return []
    sys.path.append(os.path.join(ROOT, "timeline"))
    import tl
    from pathlib import Path
    return tl.blob(Path(snap_dir), it).decode("utf-8").splitlines()[:limit]


def service_version(snap_dir):
    """The tenant's Workday service version in a daily snapshot, or None when no row carries it."""
    with open(os.path.join(snap_dir, "manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    seen = collections.Counter()
    for it in man.get("items", []):
        if it.get("status") != "ok" or it.get("mode") != "full" or not it.get("file"):
            continue
        for line in _first_lines(snap_dir, it, ROWS_READ):
            v = json.loads(line).get(VERSION_FIELD)
            v = v.get("descriptor") if isinstance(v, dict) else v
            if isinstance(v, str) and v and not v.startswith("h:"):
                seen[v] += 1
    return seen.most_common(1)[0][0] if seen else None


def environment(snap_dir):
    with open(os.path.join(snap_dir, "manifest.json"), encoding="utf-8") as f:
        env = json.load(f).get("environment")
    return env if env in ("production", "preview") else "production"


def failed(snap_dir, readable):
    """Why a snapshot cannot give a score (None when it can): no source readable, or more than half failed."""
    with open(os.path.join(snap_dir, "manifest.json"), encoding="utf-8") as f:
        items = json.load(f).get("items", [])
    bad = sum(1 for it in items if it.get("status") not in ("ok", "partial"))
    if not readable:
        return "no source in the snapshot could be read"
    if items and bad > FAILED_SHARE * len(items):
        return f"{bad} of {len(items)} sources failed"
    return None


def is_release(version, env, last_good):
    """A release run: the first good run, or a run whose service version or environment differs from the last good one."""
    return last_good is None or (version is not None and (version, env) != (last_good.get("service_version"), last_good.get("environment")))


def carry_release_only(results, last_release, run_id_of_release, ids):
    """Results with the release-only checks taken from the last release run (in place); returns the ids carried."""
    carried = []
    for cid in ids:
        prev = (last_release or {}).get(cid)
        if prev is None:
            results[cid] = {"status": "skipped", "detail": "ReleaseOnly"}
        else:
            results[cid] = dict(prev, carried_from=run_id_of_release)
            carried.append(cid)
    return carried


def error_point(point, prev, why):
    """The point of a failed run: the previous score left in place, the run recorded as an error."""
    keep = ("score", "band", "coverage", "score_runnable", "band_runnable", "status", "reads", "service_version", "environment")
    out = dict(point, run_status="error", error=why, release=None, carried_from=prev["snapshot"] if prev else None)
    for k in keep:
        out[k] = (prev or {}).get(k, {} if k in ("status", "reads") else None)
    return out


def diffs(points):
    """Per release run after the first good one: checks whose status changed since the last good run before it."""
    out, last = [], None
    for p in points:
        if p.get("run_status") == "error":
            continue
        if p.get("release") and last is not None:
            changed = sorted(c for c in set(last["status"]) | set(p["status"]) if last["status"].get(c) != p["status"].get(c))
            out.append({"release": p["release"], "from": last["snapshot"], "to": p["snapshot"],
                        "from_version": last.get("service_version"), "changed": [{"id": c, "from": last["status"].get(c), "to": p["status"].get(c)} for c in changed]})
        last = p
    return out
