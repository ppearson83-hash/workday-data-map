"""Read every column of the shared target schema from SQL (no database needed).

Sources: blueprint/core/migrations/*.sql (the canonical shared core), blueprint/hr/schema.sql,
blueprint/finance/schema.sql, blueprint/psa/schema.sql. Handles CREATE TABLE and ALTER TABLE ... ADD COLUMN.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [('core', 'blueprint/core/migrations/*.sql'), ('hr', 'blueprint/hr/schema.sql'),
           ('finance', 'blueprint/finance/schema.sql'), ('psa', 'blueprint/psa/schema.sql')]
NOT_COLUMNS = {'primary', 'foreign', 'unique', 'constraint', 'check', 'exclude', 'like'}


def _strip_comments(sql: str) -> str:
    sql = re.sub(r'/\*.*?\*/', ' ', sql, flags=re.S)
    return re.sub(r'--[^\n]*', '', sql)


def _split_top(body: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(''.join(cur)); cur = []
        else:
            cur.append(ch)
    parts.append(''.join(cur))
    return [p.strip() for p in parts if p.strip()]


def _name(tok: str) -> str:
    return tok.strip().strip('"').split('.')[-1].strip('"').lower()


def columns_in(sql: str) -> list[tuple[str, str]]:
    sql = _strip_comments(sql)
    out: list[tuple[str, str]] = []
    for m in re.finditer(r'create\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?([\w."]+)\s*\(', sql, re.I):
        start, depth, i = m.end(), 1, m.end()
        while depth and i < len(sql):
            depth += {'(': 1, ')': -1}.get(sql[i], 0); i += 1
        table = _name(m.group(1))
        if re.match(r'\s*partition\s+of', sql[m.end():], re.I):
            continue
        for part in _split_top(sql[start:i - 1]):
            first = part.split()[0]
            if first.lower() in NOT_COLUMNS:
                continue
            out.append((table, _name(first)))
    for m in re.finditer(r'alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?([\w."]+)\s+(.*?);', sql, re.I | re.S):
        for a in re.finditer(r'add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?([\w"]+)\s', m.group(2), re.I):
            if a.group(1).lower() not in NOT_COLUMNS:
                out.append((_name(m.group(1)), _name(a.group(1))))
    return out


def all_columns(root: Path = ROOT, extra: list[Path] | None = None) -> list[tuple[str, str, str, str]]:
    """(area, file, table, column) for every column, in file order."""
    rows = []
    for area, pattern in SOURCES:
        for f in sorted(root.glob(pattern)):
            for t, c in columns_in(f.read_text(encoding='utf-8')):
                rows.append((area, str(f.relative_to(root)), t, c))
    for f in extra or []:
        for t, c in columns_in(f.read_text(encoding='utf-8')):
            rows.append(('core', f.name, t, c))
    return rows
