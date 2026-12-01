"""The one place that knows where the knowledge bases live.

Every consumer (pipeline/processes.py, mcp/build_bundle.py, kb.validate,
kb.gen_manifest, kb.build_bp_aliases, the tests) reads the HR, PSA and Finance
knowledge bases through this module, from the pinned snapshot committed under
kb/snapshot/<kb>/. Nothing reads the research threads' master folders except
`python3 -m kb.refresh`, which re-copies them into the snapshot and shows the diff.

    from kb import snapshot
    p = snapshot.path("hr", "data/bp_op_links.csv")    # verified, manifest-listed file
    snapshot.hashes()                                    # {"finance": sha, "hr": sha, "psa": sha}

path() refuses a file that is not listed in the snapshot's kb_manifest.json and,
the first time a KB is used, checks every listed file's sha256 against the
manifest, so a build can never run on a snapshot edited without its manifest."""
import fnmatch
import hashlib
import json
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = REPO / "kb" / "snapshot"
KBS = ("finance", "hr", "psa")
HASH_LIST = ROOT / "SNAPSHOT.json"

# Master folders written by the research threads (shared project files). Only
# kb.refresh reads them; the build and the tests never do.
MASTERS = {
    "hr": Path("/mnt/project-files/hr-kb"),
    "psa": Path("/mnt/project-files/psa-kb"),
    "finance": Path("/mnt/project-files/finance-kb"),
}
# Not copied into the snapshot: build inputs and scripts, and anything read from
# a customer tenant (SEC-003: tenant records must not reach the public repo or site).
EXCLUDE_DIRS = ("source/", "scripts/", "tenant/")
EXCLUDE_NAMES = ("*tenant*",)
# Tenant values inside files that are copied: kb.refresh drops these CSV columns and
# rewrites these text patterns (agreed with SEC-003). in_tenant flags and source=tenant
# rows stay; they carry no tenant values.
REDACT_COLUMN_PREFIXES = ("tenant_",)
# Rows read from the demo tenant (domain x group grants, tenant functional areas) in the HR KB.
# Finance's source=tenant rows only name Workday-delivered BP types and stay (SEC-003).
REDACT_ROWS = {"hr": ("source", "tenant")}
REDACT_TEXT = ((r"(demo tenant) [A-Za-z0-9_-]+/[A-Za-z0-9_-]+", r"\1 (name not copied)"),)


# Whole files built from tenant reads (group nodes, grant tables in prose, tenant counts).
# No consumer reads them.
EXCLUDE_FILES = {
    "hr": ("README.md", "data/kb_graph_nodes.csv", "data/kb_sanity_report.json", "data/manifest.json"),
    "finance": ("README.md",),   # tenant counts and findings in prose
}
# Columns that hold tenant values under a non-tenant name (conform_contract.py renamed
# tenant_approval_groups to bp_approvers in the Finance chain).
REDACT_COLUMNS = {("finance", "finance_chain.csv"): ("bp_approvers",)}
# Columns naming security groups: blanked on any row whose source starts with "tenant",
# so a tenant-only BP keeps its Workday-delivered name but not the tenant's groups.
GROUP_COLUMNS = ("initiators", "initiating_groups", "approving_groups", "approvers", "view_groups",
                 "bp_initiators", "bp_approvers", "typical_security_groups", "security_group", "groups")


def excluded(rel: str, kb: str = None) -> bool:
    """True if a master file (path relative to its KB folder) stays out of the snapshot."""
    name = rel.rsplit("/", 1)[-1]
    return (rel.startswith(EXCLUDE_DIRS) or any(fnmatch.fnmatch(name.lower(), p) for p in EXCLUDE_NAMES)
            or "__pycache__" in rel.split("/") or rel in EXCLUDE_FILES.get(kb, ()))


def _check_kb(kb: str):
    if kb not in KBS:
        raise KeyError(f"unknown knowledge base {kb!r}; expected one of {KBS}")


def kb_dir(kb: str) -> Path:
    _check_kb(kb)
    return ROOT / kb


def config_path(kb: str) -> Path:
    _check_kb(kb)
    return REPO / "kb" / "config" / f"{kb}.json"


def manifest_path(kb: str) -> Path:
    return kb_dir(kb) / "kb_manifest.json"


@lru_cache(maxsize=None)
def manifest(kb: str) -> dict:
    return json.load(open(manifest_path(kb)))


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def files_on_disk(d: Path):
    """Relative posix paths of every file under d, sorted."""
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts)


def problems(kb: str):
    """Integrity problems in one snapshot: files that differ from, or are missing
    from, its kb_manifest.json. Empty list when the snapshot is intact."""
    d, out = kb_dir(kb), []
    listed = {f["path"]: f["sha256"] for f in manifest(kb)["files"]}
    on_disk = set(files_on_disk(d)) - {"kb_manifest.json"}
    out += [f"{kb}/{p}: on disk but not in kb_manifest.json" for p in sorted(on_disk - set(listed))]
    for p, want in sorted(listed.items()):
        if p not in on_disk:
            out.append(f"{kb}/{p}: in kb_manifest.json but missing")
        elif sha256(d / p) != want:
            out.append(f"{kb}/{p}: sha256 differs from kb_manifest.json")
    return out


@lru_cache(maxsize=None)
def verify(kb: str) -> None:
    bad = problems(kb)
    if bad:
        raise RuntimeError("knowledge base snapshot does not match its manifest "
                           "(run python3 -m kb.refresh, or regenerate the manifest):\n  " + "\n  ".join(bad))


def path(kb: str, rel: str) -> Path:
    """Path of one file in a snapshot. Raises if the file is not in the KB's manifest
    or if any file in the snapshot has changed since the manifest was generated."""
    verify(kb)
    if rel not in {f["path"] for f in manifest(kb)["files"]}:
        raise FileNotFoundError(f"{rel} is not in the {kb} snapshot (kb/snapshot/{kb}/kb_manifest.json)")
    return kb_dir(kb) / rel


def has(kb: str, rel: str) -> bool:
    """True if the snapshot's manifest lists this file."""
    return rel in {f["path"] for f in manifest(kb)["files"]}


def tree_sha(d: Path) -> str:
    """sha256 over (relative path, file sha256) of every file under d, the manifest included."""
    h = hashlib.sha256()
    for f in files_on_disk(d):
        h.update(f.encode() + b"\0" + sha256(d / f).encode() + b"\0")
    return h.hexdigest()


def snapshot_sha(kb: str) -> str:
    return tree_sha(kb_dir(kb))


def hashes() -> dict:
    """{kb: snapshot sha256} for every KB. data/manifest.json and the MCP bundle record these."""
    return {kb: snapshot_sha(kb) for kb in KBS}


def hash_list() -> dict:
    """The committed hash list (kb/snapshot/SNAPSHOT.json)."""
    return json.load(open(HASH_LIST))
