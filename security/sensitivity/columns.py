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
    tok = tok.strip()
    if tok.startswith('"') and tok.endswith('"') and '.' not in tok:
        return tok[1:-1].lower()
    return tok.split('.')[-1].strip('"').lower()


def _clean(sql: str) -> str:
    """One pass: drop comments and empty every '...' literal, so a ')' or '--' in a default (or an apostrophe in a
    comment) can't break parsing."""
    sql = re.sub(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", lambda m: "''" if m.group(0).startswith("'") else ' ', sql, flags=re.S)
    # Function bodies and DO blocks: their statements run later or elsewhere (a drop table inside one must not drop
    # the table from the schema), so each dollar-quoted body becomes an empty one.
    return re.sub(r'\$(\w*)\$.*?\$\1\$', '$$ $$', sql, flags=re.S)


NAME = r'(?:"[^"]+"|[\w.]+)'


def columns_in(sql: str, cols: dict | None = None) -> list[tuple[str, str]]:
    """Apply one SQL file's DDL to `cols` ({table: [columns]}) and return the (table, column) pairs it now holds."""
    cols = {} if cols is None else cols
    sql = _clean(sql)
    for stmt in sql.split(';'):
        m = re.match(rf'\s*create\s+(?:(?:global\s+|local\s+)?(temp|temporary)\s+|unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?({NAME})\s*(.*)', stmt, re.I | re.S)
        if m:
            if m.group(1):
                continue  # temporary tables are not part of the schema
            table, rest = _name(m.group(2)), m.group(3).lstrip()
            if re.match(r'partition\s+of', rest, re.I):
                continue
            if not rest.startswith('('):
                cols.setdefault(table, []).append('?create_table_as: list the columns explicitly')
                continue
            depth, i = 0, 0
            for i, ch in enumerate(rest):
                depth += {'(': 1, ')': -1}.get(ch, 0)
                if depth == 0:
                    break
            for part in _split_top(rest[1:i]):
                first = re.match(NAME, part).group(0)
                if first.lower() == 'like':
                    cols.setdefault(table, []).append('?like: list the columns explicitly')
                elif first.lower() not in NOT_COLUMNS:
                    cols.setdefault(table, []).append(_name(first))
            continue
        m = re.match(rf'\s*drop\s+table\s+(?:if\s+exists\s+)?(.*)', stmt, re.I | re.S)
        if m:
            for t in re.findall(NAME, re.sub(r'\b(cascade|restrict)\s*$', '', m.group(1).strip(), flags=re.I)):
                if '.' in t.strip('"') and not t.lower().startswith('public.'):
                    continue  # another schema's table of the same name
                cols.pop(_name(t), None)
            continue
        m = re.match(rf'\s*alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?({NAME})\s+(.*)', stmt, re.I | re.S)
        if not m:
            continue
        table, body = _name(m.group(1)), m.group(2)
        r = re.match(rf'rename\s+(?:column\s+)?({NAME})\s+to\s+({NAME})', body, re.I)
        if r:
            lst = cols.setdefault(table, [])
            old, new = _name(r.group(1)), _name(r.group(2))
            cols[table] = [new if c == old else c for c in lst] if old in lst else lst + [new]
            continue
        r = re.match(rf'rename\s+to\s+({NAME})', body, re.I)
        if r:
            cols[_name(r.group(1))] = cols.pop(table, [])
            continue
        for action in _split_top(body):
            a = re.match(rf'add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?({NAME})', action, re.I)
            d = re.match(rf'drop\s+(?:column\s+)?(?:if\s+exists\s+)?({NAME})', action, re.I)
            if a and _name(a.group(1)) not in NOT_COLUMNS:
                cols.setdefault(table, []).append(_name(a.group(1)))
            elif d and _name(d.group(1)) not in NOT_COLUMNS:
                cols[table] = [c for c in cols.get(table, []) if c != _name(d.group(1))]
    return [(t, c) for t, lst in cols.items() for c in lst]


def all_columns(root: Path = ROOT, extra: list[Path] | None = None) -> list[tuple[str, str, str, str]]:
    """(area, file, table, column) for every column after all DDL in each area is applied in file order."""
    rows = []
    for area, pattern in SOURCES:
        files = sorted(root.glob(pattern)) + (list(extra or []) if area == 'core' else [])
        cols: dict = {}
        where: dict = {}
        for f in files:
            before = {(t, c) for t, lst in cols.items() for c in lst}
            for t, c in columns_in(f.read_text(encoding='utf-8'), cols):
                if (t, c) not in before:
                    where[(t, c)] = str(f.relative_to(root)) if f.is_relative_to(root) else f.name
        for t, lst in cols.items():
            for c in lst:
                rows.append((area, where.get((t, c), ''), t, c))
    return rows
