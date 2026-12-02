"""Canonical join-key formats and resolvers. The rules here are the executable
form of kb/kb-contract.md, section "Join keys"; change both together."""
import csv
import re
from pathlib import Path

CONTRACT_VERSION = "1.1"   # 1.1 (MAP-018): column_ref and source_ref kinds; 1.0 rules unchanged
MULTI_SEP = " | "
REPO = Path(__file__).resolve().parent.parent

CATALOG_GENERIC_DOMAINS = {"Public Reporting Items", "Audits: Workday Support", "Internal Requests (public)"}
KINDS = ("table_id", "bp_id", "op_id", "domain_id", "group_id", "column_ref", "source_ref", "typed_ref")
# Data sources that are not API operations: a WQL data source alias, a Workday report, or something outside Workday.
SOURCE_KINDS = ("wql", "report", "external")
V1_1_KINDS = ("column_ref", "source_ref")   # a manifest that declares one of these says contract_version 1.1
# Prefixes allowed in typed_ref columns (graph node ids, mixed-kind columns).
TYPED_PREFIX = {"table": "table_id", "bp": "bp_id", "op": "op_id", "domain": "domain_id",
                "group": "group_id", "column": "column_ref", "bo": "name", "area": "name"}

_FORMATS = {
    "table_id": re.compile(r"[a-z0-9][a-z0-9_]*"),
    "bp_id": re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*"),
    "op_id": re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*\.[A-Za-z][A-Za-z0-9_-]*"),
    # Names: exact Workday display name. No surrounding spaces, no newlines,
    # no multi-value separator, no typed prefix like "domain:".
    "domain_id": re.compile(r"(?!(?:table|bp|op|domain|group|bo|area):)[^\s|](?:[^\n|]*[^\s|])?"),
    "group_id": re.compile(r"(?!(?:table|bp|op|domain|group|bo|area):)[^\s|](?:[^\n|]*[^\s|])?"),
    "name": re.compile(r"[^\s|](?:[^\n|]*[^\s|])?"),
    # table_id.column, both catalog names (contract 1.1).
    "column_ref": re.compile(r"[a-z0-9][a-z0-9_]*\.[a-z0-9][a-z0-9_]*"),
    # wql:<data source alias or 'any'>, report:<snake_case report name>, external:<snake_case name> (contract 1.1).
    "source_ref": re.compile(r"(?:wql:[A-Za-z][A-Za-z0-9_]*|report:[a-z][a-z0-9_]*|external:[a-z][a-z0-9_]*)"),
}


def slug(s: str) -> str:
    """Lowercase, runs of non-alphanumerics to one underscore."""
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def bp_id_from_name(name: str) -> str:
    """Canonical bp_id for a Workday business process type name: drop any
    parenthetical, keep the part before ' / ', snake_case the rest."""
    base = re.sub(r"\([^)]*\)", "", name).split(" / ")[0]
    return slug(base)


def check_format(kind: str, value: str):
    """Return None if value is in canonical format, else a short reason."""
    if kind == "typed_ref":
        if ":" not in value:
            return "typed_ref without '<kind>:' prefix"
        prefix, rest = value.split(":", 1)
        if prefix not in TYPED_PREFIX:
            return f"unknown typed_ref prefix '{prefix}'"
        inner = check_format(TYPED_PREFIX[prefix], rest)
        return f"{prefix}: {inner}" if inner else None
    rx = _FORMATS[kind]
    return None if rx.fullmatch(value) else f"not a canonical {kind}"


class Resolver:
    """Resolves canonical ids against the reference data in data/ and the
    canonical BP registry kb/bp_registry.csv."""

    def __init__(self, data_dir=REPO / "data", bp_registry=REPO / "kb" / "bp_registry.csv"):
        import pyarrow.parquet as pq
        data_dir = self.data_dir = Path(data_dir)
        self.tables = set(pq.read_table(data_dir / "tables.parquet", columns=["table_name"]).column(0).to_pylist())
        apis = pq.read_table(data_dir / "apis.parquet", columns=["name", "segment"]).to_pylist()
        self.ops = {}
        for r in apis:
            seg = slug(r["segment"])
            op = r["name"][len(seg) + 1:] if r["name"].startswith(seg + "_") else r["name"]
            self.ops[f"{seg}.{op.lower()}"] = r["name"]  # keys are lowercase on both sides
        cols = pq.read_table(data_dir / "columns.parquet", columns=["table_name", "column_name"]).to_pydict()
        self.columns = {f"{t}.{c}" for t, c in zip(cols["table_name"], cols["column_name"])}
        self.domains = set(pq.read_table(data_dir / "domains.parquet", columns=["domain"]).column(0).to_pylist())
        # Catalog domains that pipeline/build.py (GENERIC) leaves out of domains.parquet.
        self.domains |= CATALOG_GENERIC_DOMAINS
        with open(bp_registry, newline="") as f:
            self.bps = {r["bp_id"] for r in csv.DictReader(f)}
        aliases = Path(bp_registry).with_name("bp_aliases.csv")
        self.bp_aliases = {}
        if aliases.exists():
            with open(aliases, newline="") as f:
                for r in csv.DictReader(f):
                    self.bp_aliases.setdefault(r["alias"], r["canonical_bp_id"])

    def suggest(self, kind: str, value: str):
        """Canonical replacement for a non-canonical value, if the alias table knows one."""
        if kind == "typed_ref" and value.startswith("bp:"):
            s = self.suggest("bp_id", value[3:])
            return f"bp:{s}" if s else None
        if kind == "bp_id":
            s = self.bp_aliases.get(value)
            return s if s and s != value else None
        return None

    def op_key(self, op_id: str) -> str:
        service, operation = op_id.split(".", 1)
        return f"{slug(service)}.{operation.lower()}"

    def resolves(self, kind: str, value: str):
        """True/False, or None when the kind has no reference list."""
        if kind == "table_id":
            return value in self.tables
        if kind == "op_id":
            return self.op_key(value) in self.ops
        if kind == "domain_id":
            return value in self.domains
        if kind == "bp_id":
            return value in self.bps
        if kind == "column_ref":
            return value in self.columns
        if kind == "typed_ref":
            prefix, rest = value.split(":", 1)
            return self.resolves(TYPED_PREFIX[prefix], rest)
        return None
