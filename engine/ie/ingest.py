"""Ingest step (INT-028, SEC-022): the only way supplier material reaches a model.

A supplier asked for a sample file often sends a real one. Before an AI agent (or any model call) reads a sample,
spec extract or email attachment, pass it through prepare(): it runs the PII gate (security/pii/detect.py gate())
and returns only the scrubbed text and a report that names rules and places, never values. When the report is not
ok, nothing goes to the model: ask the supplier for a synthetic file instead.

    python3 -m ie ingest SAMPLE [SAMPLE ...]    prints the safe text, or exits 1 with the report only
"""
import importlib.util, json, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DETECT = os.path.join(ROOT, 'security', 'pii', 'detect.py')


class SampleRefused(ValueError):
    """The sample still holds real-looking people after scrubbing; report says where (never what)."""

    def __init__(self, report):
        super().__init__(f"{report['file']}: real-looking people remain after scrubbing; ask the supplier for a synthetic file")
        self.report = report


def _detect():
    spec = importlib.util.spec_from_file_location('pii_detect', DETECT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault('pii_detect', mod)
    spec.loader.exec_module(mod)
    return mod


def prepare(text, name='sample', strict=False):
    """(safe_text, report) for a model to read. Raises SampleRefused when the gate is not ok, so a caller cannot
    forward unsafe text by forgetting to check. Supplier samples never get the fictional-names allowance.
    strict: refuse anything the gate found, even when scrubbing removed it. Use it for material that should hold
    no people at all (a field list, an OpenAPI file, an XSD): finding one means the wrong file was sent."""
    safe, report = _detect().gate(text, name)
    if not report['ok'] or (strict and report['found']):
        raise SampleRefused(report)
    return safe, report


def prepare_file(path):
    """The report names the file only as 'sample' plus its extension: a supplier's file name can itself hold a
    person's name or e-mail, and the report is shown to a model."""
    with open(path, encoding='utf-8-sig', errors='replace') as f:
        return prepare(f.read(), 'sample' + os.path.splitext(path)[1].lower()[:8])


def main(paths):
    bad = 0
    for p in paths:
        try:
            safe, report = prepare_file(p)
        except SampleRefused as e:
            print(json.dumps(e.report, indent=2), file=sys.stderr)
            bad += 1
            continue
        if report['scrubbed']:
            print(json.dumps(report, indent=2), file=sys.stderr)
        sys.stdout.write(safe)
    return 1 if bad else 0
