"""HC-D-032, several workers paid into the same bank account (TH-021, used by the payroll pack TH-009).

The rule reads only the fields the catalogue declares for HC-D-032 (FIELDS) and decides from the joint-account
declaration flag alone: no worker file, name or relationship is read. A bank account shared by two or more payees is
green when every payee paid into it declared it as joint; otherwise it counts as undeclared. Account keys are salted
and hashed before anything is kept, so no account number or IBAN reaches the result (SEC-010).

Thresholds (backlog/health/checks.json HC-D-032): green no undeclared shared account, amber 1-2, red more than 2.
Stdlib only."""
import hashlib, hmac

# The catalogue's declared fields for HC-D-032 (query.fields without the "settlement_account." prefix).
FIELDS = ("payee", "bank_id", "account_number_masked", "iban_masked", "inactive", "joint_account_declared")
AMBER_MAX = 2


def account_hash(salt, row):
    """Salted hash of the account key (bank id + masked number or IBAN). salt is bytes kept outside the result."""
    key = "|".join(str(row.get(k) or "") for k in ("bank_id", "account_number_masked", "iban_masked"))
    return hmac.new(salt, key.encode(), hashlib.sha256).hexdigest()[:16]


def evaluate(rows, salt):
    """rows: settlement accounts with FIELDS only. Returns {status, shared, undeclared, evidence}; evidence holds the
    salted account hashes of undeclared shared accounts and their payee counts, never a payee or account value."""
    if not isinstance(salt, bytes) or len(salt) < 16:
        raise ValueError("salt must be at least 16 random bytes kept outside the result")
    extra = {k for r in rows for k in r} - set(FIELDS)
    if extra:
        raise ValueError(f"HC-D-032 reads only its declared fields; got {sorted(extra)}")
    return evaluate_keyed([{"account_key": account_hash(salt, r), "payee_key": str(r.get("payee")), "inactive": bool(r.get("inactive")),
                            "joint": r.get("joint_account_declared") is True} for r in rows])


def evaluate_keyed(rows):
    """The same rule on rows already reduced to keys (TH-009 payroll pack): {account_key, payee_key, inactive, joint}.
    The keys are salted hashes made in the extract, so the rule never sees an account or payee value."""
    groups = {}
    for r in rows:
        if r.get("inactive"):
            continue
        g = groups.setdefault(r["account_key"], {"payees": set(), "declared": True})
        g["payees"].add(r["payee_key"])
        g["declared"] = g["declared"] and r.get("joint") is True
    shared = {h: g for h, g in groups.items() if len(g["payees"]) > 1}
    undeclared = sorted(h for h, g in shared.items() if not g["declared"])
    n = len(undeclared)
    return {"status": "green" if n == 0 else "amber" if n <= AMBER_MAX else "red",
            "shared": len(shared), "undeclared": n,
            "evidence": [{"account_hash": h, "payees": len(shared[h]["payees"])} for h in undeclared]}
