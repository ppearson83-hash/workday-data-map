"""Decision register (INT-013): Workday values a supplier's code set cannot carry are never recoded silently.

A coded field (the spec lists `allowed` codes) whose transform can turn an unmapped or blank value into something
else (a value map's `else`, or default()) is only built when knowledge/decision_register.yaml has an entry for that
code set with a named owner and a recorded outcome. Entries are keyed by concept and code set, so a second interface
with the same code set reuses the decision without its own decisions.yaml entry."""
import os, yaml
from . import runtime, transforms

REGISTER = os.path.join(os.path.dirname(__file__), '..', 'knowledge', 'decision_register.yaml')


def load(path=None):
    return (yaml.safe_load(open(path or REGISTER)) or {}).get('decisions') or []


def key(concept, codes):
    return concept, tuple(sorted(str(c) for c in codes))


def recodes(row):
    """The ways this field's transform can send a value the source did not hold: [(kind, value)]."""
    out = []
    for o in row['transform']:
        if o['op'] == 'map' and 'else' in o:
            out.append(('map_else', str(o['else'])))
        elif o['op'] == 'default':
            out.append(('default', str(o['value'])))
    return out


def link(spec, mapping, register):
    """Attach the register entry to each coded field that needs one. Returns (links {field_id: entry}, problems)."""
    fields = {(r['id'], f['id']): f for r in spec['records'] for f in r['fields']}
    for d in register:
        bad = [k for k in ('id', 'code_set', 'handling') if k not in d] or \
              ([] if isinstance(d.get('code_set'), dict) and {'concept', 'codes'} <= set(d['code_set']) else ['code_set.concept/codes'])
        if bad or d['handling'] not in ('exception', 'unknown', 'default'):
            raise ValueError(f"decision register entry {d.get('id', '?')}: missing {', '.join(bad) or 'valid handling'} "
                             f"(handling must be exception, unknown or default)")
    idx = {key(d['code_set']['concept'], d['code_set']['codes']): d for d in register}
    links, problems = {}, []
    for row in mapping['fields']:
        f = fields.get((row['record'], row['field_id'])) or {}
        rc = recodes(row)
        if not f.get('allowed') or not rc or row['source']['kind'] not in runtime.INPUT_KINDS:   # a hand-off key recodes like a report column (HR-010)
            continue
        k = key(row.get('code_set_of') or row.get('concept') or f.get('concept') or '', [a['code'] for a in f['allowed']])
        d = idx.get(k)
        name = row['name']
        if not d:
            what = ', '.join(f"{kind} sends {v!r}" for kind, v in rc)
            problems.append(f"field {name}: {what} for values the supplier cannot carry, and the decision register has "
                            f"no entry for code set {k[0]} {list(k[1])}")
            continue
        missing = [x for x in ('owner', 'outcome', 'reason', 'date') if not str(d.get(x) or '').strip()]
        if missing:
            problems.append(f"field {name}: decision {d['id']} has no {' or '.join(missing)} recorded")
        for kind, v in rc:
            if kind == 'map_else' and d['handling'] == 'default':
                problems.append(f"field {name}: a value map sends unmapped values as {v!r}, but decision {d['id']} only "
                                f"allows filling a blank (default); unmapped non-blank values must not be recoded")
            elif kind == 'default' and d['handling'] != 'default':
                problems.append(f"field {name}: default() to {v!r} on a coded personal field is not allowed by "
                                f"decision {d['id']} (handling {d['handling']})")
            elif v != str(d.get('send', '')):
                problems.append(f"field {name}: sends {v!r} but decision {d['id']} says {d.get('send', '')!r}")
        links[(row['record'], row['field_id'])] = d
    return links, problems


def hit(row, raw):
    """True when this raw value is one the decision is about (unmapped by the value map, or blank before default)."""
    v = '' if raw is None else str(raw)
    for o in row['transform']:
        if o['op'] == 'map' and 'else' in o and v not in o['values']:
            return True
        if o['op'] == 'default' and v == '':
            return True
        v = transforms.apply([o], v)
    return False


def affected(mapping, links, entries):
    """Run record: how many people each decision touched in this run, per field. Counts only, never names or ids."""
    out = []
    for row in mapping['fields']:
        d = links.get((row['record'], row['field_id']))
        if d:
            n = sum(1 for e in entries if hit(row, runtime.raw(e, row['alias'])))
            out.append({'decision': d['id'], 'field': row['name'], 'handling': d['handling'], 'people_affected': n})
    return out


def exception_cells(mapping, entries, register=None):
    """HR-010: the (row number, field name) cells a register decision with handling `exception` leaves blank in this
    run. The decision says the supplier rejects that row until the source is corrected, so a schema or spec check on
    exactly that cell is the recorded outcome, not a fault in the file."""
    by_id = {d['id']: d for d in load(register)}
    cells = set()
    for row in mapping['fields']:
        d = by_id.get(row.get('decision'))
        if d and d['handling'] == 'exception':
            cells |= {(i, row['name']) for i, e in enumerate(entries, 1) if hit(row, runtime.raw(e, row['alias']))}
    return cells
