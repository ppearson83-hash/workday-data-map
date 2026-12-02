"""Agent use, delegated (OAuth/API) access and per-person activity, from a tenant capture.

Input is a capture file shaped like activity/fixtures/synthetic_capture.json: one key per source in
activity/sources.json, each with "rows". Real captures are tenant data and stay in the private store
(/mnt/project-files/tenant-captures/...). This module never fetches; it only reads a capture.

    python -m activity.build <capture.json> --out <dir>    # writes model.json and activity.html
    python -m activity.build <private store> --out <dir>    # every daily snapshot in <store>/daily/snapshots (ACT-003)

Output for a real capture must go outside the repo (SEC-003); only the synthetic fixture may be written inside it.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN_RE = re.compile(r"^Refresh Token belonging to (?P<account>.+?) for (?P<client>.+)$")
SKILL_RE = re.compile(r"^.+? \([0-9a-f]+\) - (?P<skill>.+) \((?P<state>Enabled|Disabled|Non-Configurable)\)$")
DELEGATED_AUTH = {"OAuth 2.0"}
INTERACTIVE_ORIGIN = {"UI"}


def rows(cap: dict, key: str) -> list[dict]:
    return (cap.get(key) or {}).get("rows", [])


def person_name(account: str) -> str:
    """'jdoe / Jordan Doe' -> 'Jordan Doe'. Accounts without a slash are returned as they are."""
    return account.split(" / ", 1)[1] if " / " in account else account


def parse_token(row: dict) -> dict:
    """Accept either the raw WQL row (oAuth20RefreshToken descriptor) or a pre-split row (account, api_client)."""
    if "account" in row and "api_client" in row:
        account, client = row["account"], row["api_client"]
    else:
        d = row.get("oAuth20RefreshToken")
        d = d.get("descriptor", "") if isinstance(d, dict) else (d or "")
        m = TOKEN_RE.match(d)
        account, client = (m["account"], m["client"]) if m else (d, "unknown")
    return {"account": account, "api_client": client, "created": row.get("createdMoment"),
            "expires": row.get("refreshTokenExpirationTime"), "non_expiring": bool(row.get("non_ExpiringRefreshToken"))}


def skill_states(cfg) -> dict:
    """skillConfiguration as a dict {skill: state} or as raw WQL descriptors."""
    if isinstance(cfg, dict):
        return dict(cfg)
    out = {}
    for item in cfg or []:
        d = item.get("descriptor", "") if isinstance(item, dict) else str(item)
        m = SKILL_RE.match(d)
        if m:
            out[m["skill"]] = m["state"]
    return out


def _d(v):
    return v.get("descriptor") if isinstance(v, dict) else v


def agent_inventory(cap: dict) -> list[dict]:
    regs = {_d(r["agent"]): r for r in rows(cap, "allAgentRegistrations")}
    out = []
    for a in rows(cap, "allAgentDefinitions"):
        name = _d(a["agent"])
        skills = [_d(s) for s in a.get("skill", [])]
        reg = regs.get(name)
        states = skill_states(reg.get("skillConfiguration")) if reg else {}
        if reg and reg.get("agentActive"):
            status = "active"
        elif reg:
            status = "registered_inactive"
        else:
            status = "available"
        out.append({"agent": name, "built_by": _d(a.get("builtBy")) or "", "available_since": (a.get("createdMoment") or "")[:10],
                    "status": status, "registered_on": (reg or {}).get("registrationDate"),
                    "last_activated": (reg or {}).get("lastActivationDate"),
                    "skills": len(skills), "skills_enabled": sorted(k for k, v in states.items() if v == "Enabled"),
                    "skills_disabled": sorted(k for k, v in states.items() if v == "Disabled")})
    order = {"active": 0, "registered_inactive": 1, "available": 2}
    return sorted(out, key=lambda r: (order[r["status"]], r["agent"]))


def is_delivered_client(name: str) -> bool:
    """Workday's own internal OAuth clients (e.g. the recruiting candidate client) are not customer agents."""
    return name.endswith("Internal Client")


def delegated_access(cap: dict) -> dict:
    tokens = [parse_token(r) for r in rows(cap, "oAuth20RefreshTokenDataSource")]
    clients: dict[str, dict] = {}
    for t in tokens:
        c = clients.setdefault(t["api_client"], {"api_client": t["api_client"], "delivered": is_delivered_client(t["api_client"]),
                                                  "accounts": set(), "tokens": 0, "non_expiring": 0, "first_grant": None, "last_grant": None})
        c["accounts"].add(t["account"]); c["tokens"] += 1; c["non_expiring"] += t["non_expiring"]
        if t["created"]:
            c["first_grant"] = min(filter(None, [c["first_grant"], t["created"]]))
            c["last_grant"] = max(filter(None, [c["last_grant"], t["created"]]))
    accounts: dict[str, dict] = defaultdict(lambda: {"interactive": 0, "delegated": 0, "other": 0, "failed": 0, "first": None, "last": None, "auth": Counter()})
    for s in rows(cap, "allSystemAccountSignons"):
        acct = _d(s.get("systemAccount") or s.get("systemAccount1"))
        if not acct:
            continue
        auth, origin = _d(s.get("authenticationType")), _d(s.get("requestOriginator"))
        a = accounts[acct]
        a["auth"][f"{auth} via {origin}"] += 1
        if s.get("failedSignOn"):
            a["failed"] += 1
        elif auth in DELEGATED_AUTH:
            a["delegated"] += 1
        elif origin in INTERACTIVE_ORIGIN:
            a["interactive"] += 1
        else:
            a["other"] += 1
        t = s.get("sign_OnTime")
        if t:
            a["first"] = min(filter(None, [a["first"], t])); a["last"] = max(filter(None, [a["last"], t]))
    clients_by_account = defaultdict(set)
    for t in tokens:
        if not is_delivered_client(t["api_client"]):
            clients_by_account[t["account"]].add(t["api_client"])
    acct_rows = []
    for name, a in accounts.items():
        kind = ("person_and_agent" if a["interactive"] and a["delegated"] else
                "agent_only" if a["delegated"] else "interactive" if a["interactive"] else "failed_only" if a["failed"] and not a["other"] else "system")
        acct_rows.append({"account": name, "kind": kind, "interactive": a["interactive"], "delegated": a["delegated"],
                          "other": a["other"], "failed": a["failed"], "first": a["first"], "last": a["last"],
                          "via": dict(a["auth"]), "api_clients": sorted(clients_by_account.get(name, []))})
    acct_rows.sort(key=lambda r: (-r["delegated"], r["account"]))
    client_rows = [{**c, "accounts": sorted(c["accounts"])} for c in clients.values()]
    client_rows.sort(key=lambda c: (c["delivered"], -(len(c["accounts"])), c["api_client"]))
    return {"clients": client_rows, "accounts": acct_rows, "tokens": tokens}


def timeline(cap: dict, account: str, ambiguous: frozenset = frozenset()) -> list[dict]:
    """Every event for one account, newest first: sign-ons, OAuth grants and business processes they started.
    Business processes carry a person's name, not the account, so names shared by more than one account (ambiguous)
    get no process events rather than someone else's."""
    who = person_name(account)
    ev = []
    for s in rows(cap, "allSystemAccountSignons"):
        if _d(s.get("systemAccount") or s.get("systemAccount1")) != account or not s.get("sign_OnTime"):
            continue
        auth, origin = _d(s.get("authenticationType")), _d(s.get("requestOriginator"))
        kind = "failed" if s.get("failedSignOn") else "delegated" if auth in DELEGATED_AUTH else "signon"
        title = {"failed": "Failed sign-on", "delegated": "API client signed in as them", "signon": "Signed in"}[kind]
        ev.append({"at": s["sign_OnTime"], "kind": kind, "source": "signons", "title": title,
                   "detail": f"{auth} via {origin}" + (f", {_d(s['deviceType'])}" if s.get("deviceType") else "")})
    for t in (parse_token(r) for r in rows(cap, "oAuth20RefreshTokenDataSource")):
        if t["account"] == account and t["created"]:
            ev.append({"at": t["created"], "kind": "grant", "source": "refresh_tokens", "title": f"Granted {t['api_client']} access",
                       "detail": "Refresh token never expires" if t["non_expiring"] else f"Refresh token expires {(t['expires'] or '')[:10]}"})
    for b in ([] if who in ambiguous else rows(cap, "businessProcessTransactions")):
        if not b.get("dateAndTimeInitiated"):
            continue
        starters = {_d(b.get(k)) for k in ("initiator", "initiatingPerson", "initiatingWorker")} - {None}
        on_behalf = _d(b.get("initiatedOnBehalfOf"))
        if who in starters or on_behalf == who:
            agent = _d(b.get("initiatingAgent"))
            ev.append({"at": b["dateAndTimeInitiated"], "kind": "agent_process" if agent else "process", "source": "bp_events",
                       "title": f"Started {_d(b.get('businessProcessType')) or 'a business process'}",
                       "detail": " ".join(filter(None, [f"by agent {agent}" if agent else "",
                                                        f"by {', '.join(sorted(starters))} on their behalf" if who not in starters and starters else "",
                                                        f"on behalf of {on_behalf}" if on_behalf and on_behalf != who else ""]))})
    login = account.split(" / ", 1)[0]
    ev += user_activity_events(cap, login)
    ev += audit_trail_events(cap, account)
    for r in rows(cap, "revokedTokens"):
        t = parse_token(r)
        if t["account"] == account and r.get("revoked_seen_at"):
            ev.append({"at": r["revoked_seen_at"], "kind": "grant", "source": "refresh_tokens", "title": f"{t['api_client']} access removed",
                       "detail": "Refresh token gone since the previous snapshot (revoked or expired)"})
    ev.sort(key=lambda e: e["at"], reverse=True)
    return ev


# Workday UI plumbing that shows up in User Activity on every page load. Kept out of the timeline as single events;
# they are counted in the session summary instead.
NOISE = re.compile(r"\((GET|POST|PUT|PATCH|DELETE)\)|\(Web Service\)$|^\w+/\S*count$")
INTERNAL = re.compile(r"\(Internal OMS\)$|^N/A:")


def user_activity_events(cap: dict, login: str) -> list[dict]:
    """userActivity rows for one login: every WRITE as its own event, the rest folded into one event per session."""
    ev, sessions = [], {}
    for r in rows(cap, "userActivity"):
        if _d(r.get("systemAccount")) != login or not r.get("requestTime"):
            continue
        task = _d(r.get("task")) or ""
        if r.get("activityCategory") == "WRITE":
            ev.append({"at": r["requestTime"], "kind": "change", "source": "user_activity", "title": f"Changed data: {task}",
                       "detail": "User activity log" + (f", {_d(r['deviceType'])}" if r.get("deviceType") else "")})
            continue
        sid = r.get("sessionID") or r["requestTime"][:13]
        s = sessions.setdefault(sid, {"first": r["requestTime"], "n": 0, "tasks": Counter()})
        s["first"] = min(s["first"], r["requestTime"]); s["n"] += 1
        if not NOISE.search(task):
            s["tasks"][task] += 1
    for sid, s in sessions.items():
        top = ", ".join(t for t, _ in s["tasks"].most_common(4))
        ev.append({"at": s["first"], "kind": "activity", "source": "user_activity", "title": f"Session: {s['n']} requests",
                   "detail": f"Tasks opened: {top}" if top else "Only page and API plumbing calls"})
    return ev


def audit_trail_events(cap: dict, account: str) -> list[dict]:
    """Audit trail (processed transactions) for one account, without Workday's internal background tasks."""
    ev = []
    for r in rows(cap, "auditTrail"):
        if _d(r.get("systemAccount")) != account or not r.get("entryMoment1"):
            continue
        task = _d(r.get("securedTaskExecuted"))
        if not task or INTERNAL.search(task):
            continue
        cu = r.get("classesUpdated") or []
        cu = cu if isinstance(cu, list) else [cu]
        classes = [c for c in (_d(c) for c in cu) if c and c != "Processed Transaction"]
        if task.startswith("Submit OAuth 2.0 Consent"):
            ev.append({"at": r["entryMoment1"], "kind": "grant", "source": "audit_trail", "title": "Consented to an API client acting as them",
                       "detail": task})
        else:
            ev.append({"at": r["entryMoment1"], "kind": "change", "source": "audit_trail", "title": task,
                       "detail": ("Updated " + ", ".join(classes[:5]) + (f" and {len(classes) - 5} more" if len(classes) > 5 else "")) if classes else "Audit trail"})
    return ev


def findings(inv: list[dict], deleg: dict) -> list[dict]:
    """Insights in the design system's shape: every one has found, why and todo."""
    out = []
    active = [a for a in inv if a["status"] == "active"]
    idle = [a for a in inv if a["status"] == "registered_inactive"]
    avail = [a for a in inv if a["status"] == "available"]
    out.append({"id": "ACT-F1", "status": "info" if active else "warning", "title": f"{len(active)} of {len(inv)} Workday agents are switched on",
                "found": f"Active: {', '.join(a['agent'] for a in active) or 'none'}. Registered but inactive: {', '.join(a['agent'] for a in idle) or 'none'}. "
                         f"{len(avail)} more are available and not registered.",
                "why": "Registered but inactive agents were paid for or trialled and then stopped, which usually means a blocker in security, data or change management.",
                "todo": "For each inactive agent, record why it stopped and the owner. For the active ones, turn on session monitoring so usage can be measured."})
    ext = [c for c in deleg["clients"] if not c["delivered"]]
    never = [c for c in ext if c["non_expiring"]]
    if ext:
        out.append({"id": "ACT-F2", "status": "warning", "title": f"{len(ext)} API clients act as named people",
                    "found": "; ".join(f"{c['api_client']} for {len(c['accounts'])} account(s)" for c in ext) + ".",
                    "why": "A refresh token lets a tool (an AI agent, script or integration) sign in as that person with all their security. Its actions show up under the person's name.",
                    "todo": "Confirm each client has an owner and a purpose, move unattended jobs to an integration system user, and review the people who granted access."})
    if never:
        out.append({"id": "ACT-F3", "status": "serious", "title": f"{sum(c['non_expiring'] for c in never)} delegated tokens never expire",
                    "found": "; ".join(f"{c['api_client']}: {c['non_expiring']}" for c in never) + ".",
                    "why": "A non-expiring token keeps working after the person changes role or leaves until someone revokes it.",
                    "todo": "Set a refresh token expiry on these API clients and revoke tokens for people who no longer need them (Manage Refresh Tokens for Integrations)."})
    both = [a for a in deleg["accounts"] if a["kind"] == "person_and_agent"]
    if both:
        out.append({"id": "ACT-F4", "status": "info", "title": f"{len(both)} people sign in themselves and through an agent",
                    "found": "; ".join(f"{a['account']}: {a['interactive']} in person, {a['delegated']} by API client" for a in both) + ".",
                    "why": "Audit trails credit both to the person, so you cannot tell what they did from what their agent did without the sign-on type.",
                    "todo": "Keep sign-on history (it ages out) and tag API-client sessions in audit reviews. Open a person's timeline to see the split."})
    return out


def model(cap: dict) -> dict:
    inv = agent_inventory(cap)
    deleg = delegated_access(cap)
    revoked = {parse_token(r)["account"] for r in rows(cap, "revokedTokens")}
    accounts = sorted(({a["account"] for a in deleg["accounts"]} | {t["account"] for t in deleg["tokens"] if not is_delivered_client(t["api_client"])}
                       | {a for a in revoked if a}))
    names = Counter(person_name(a) for a in accounts)
    ambiguous = frozenset(n for n, c in names.items() if c > 1)
    return {"captured_at": cap.get("captured_at"), "synthetic": bool(cap.get("synthetic")),
            "agents": inv, "clients": deleg["clients"], "accounts": deleg["accounts"],
            "adoption": [{"name": r.get("name") or r.get("adoptionItemName"), "status": _d(r.get("status") or r.get("adoptionItemStatus")),
                          "release": _d(r.get("release") or r.get("adoptionItemTiedToWorkdayRelease"))} for r in rows(cap, "allAdoptionItems")],
            "timelines": {a: timeline(cap, a, ambiguous) for a in accounts},
            "ambiguous_names": sorted(ambiguous),
            "findings": findings(inv, deleg),
            "blocked": cap.get("blocked", {})}


def guard_out(out: Path, cap: dict, from_fixture: bool = False) -> None:
    """SEC-003: a real capture's output never lands in the repo. Only a synthetic capture read from activity/fixtures/ may."""
    out = out.resolve()
    inside = out == ROOT or ROOT in out.parents
    if inside and not (cap.get("synthetic") and from_fixture):
        raise SystemExit(f"refusing to write tenant-derived output inside the repo ({out}); use the private store")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("capture"); ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    src_path = Path(args.capture)
    if src_path.is_dir():
        from activity.ledger import capture_from_store
        cap = capture_from_store(src_path)
    else:
        cap = json.loads(src_path.read_text())
    out = Path(args.out)
    src = Path(args.capture).resolve()
    guard_out(out, cap, from_fixture=(ROOT / "activity/fixtures") in src.parents)
    out.mkdir(parents=True, exist_ok=True)
    m = model(cap)
    (out / "model.json").write_text(json.dumps(m, indent=1))
    from activity.page import render
    (out / "activity.html").write_text(render(m))
    print(f"wrote {out/'model.json'} and {out/'activity.html'}: {len(m['agents'])} agents, {len(m['clients'])} API clients, {len(m['timelines'])} timelines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
