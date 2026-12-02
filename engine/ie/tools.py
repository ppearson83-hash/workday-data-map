"""INT-007: the engine stages as tools for a signed-in caller.

Each tool takes the spec (and decisions) as YAML text from the caller, never a path in this repository, so a spec or
decisions file never has to pass through the public map site. The tools:

  check_spec      Interface Spec Model checks and unsure fields     (same as: python -m ie check-spec)
  resolve         the mapping, as the build writes out/mapping.yaml (same as: python -m ie build, mapping.yaml)
  pick_pattern    the integration pattern and why                   (same as: python -m ie build, integration.yaml)
  compile         the full build: report definition, XSLT, tests, FDD and TDD (same as: python -m ie build)
  validate_output check a produced supplier file against the spec   (same as the build's test/test_report.json)

Rules the tools keep:
  - Read-only against the map: nothing under data/, mcp/data/ or engine/knowledge/ is written.
  - compile writes only to the caller's own workspace folder, <workspace_root>/<caller>/<run id>/.
  - No call runs without a caller identity. The transport supplies it (see ie/mcp_server.py); tools never take it
    from tool arguments, so a caller cannot name someone else.
  - Every call, refused or not, is appended to the audit log with the caller, the tool, a hash of the spec (not the
    spec itself), the outcome and the map_version. Every result carries the map_version (INT-012).
"""
import datetime, hashlib, json, os, re, shutil, uuid
import yaml
from . import build, mapver, minimise, pattern, specmodel, validate as validate_mod

ENGINE = build.ENGINE
MAX_TEXT = 1_000_000  # bytes; a supplier spec is a few kB


class Refused(ValueError):
    """The call was refused (no caller, bad input, or the spec is not ready). The message says why."""


def _yaml(text, what, required=True):
    if text in (None, ''):
        if required:
            raise Refused(f'{what} is required')
        return {}
    if not isinstance(text, str):
        raise Refused(f'{what} must be YAML text')
    if len(text.encode('utf-8')) > MAX_TEXT:
        raise Refused(f'{what} is larger than {MAX_TEXT} bytes')
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise Refused(f'{what} is not valid YAML: {e}')
    if doc is None and not required:
        return {}
    if not isinstance(doc, dict):
        raise Refused(f'{what} must be a YAML mapping')
    return doc


def _ready(spec):
    probs = specmodel.validate(spec) + [f'{r}.{f} is marked unsure: {why}' for r, f, why in specmodel.unsure(spec)]
    if probs:
        raise Refused('spec not ready:\n- ' + '\n- '.join(probs))


def _caller_dir(caller):
    """One folder per caller: a readable prefix plus a hash of the full identity, so two callers never share a
    folder and no identity (for example '..') can name a path outside the runs folder."""
    readable = re.sub(r'[^A-Za-z0-9_-]', '_', caller)[:40]
    return f"{readable}-{hashlib.sha256(caller.encode('utf-8')).hexdigest()[:16]}"


class Session:
    """One signed-in caller. `caller` comes from the transport's sign-in, never from a tool argument."""

    def __init__(self, caller, workspace_root, audit_path):
        if not isinstance(caller, str) or not caller.strip():
            raise Refused('no signed-in caller: engine tools run only for a signed-in caller')
        self.caller = caller.strip()
        root = os.path.realpath(workspace_root)
        self.workspace = os.path.join(root, _caller_dir(self.caller))
        assert os.path.dirname(self.workspace) == root
        self.audit_path = audit_path

    # ---- audit -------------------------------------------------------------------------------------------------
    def _audit(self, tool, args, outcome, detail=None):
        spec_text = (args or {}).get('spec')
        row = {
            'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
            'caller': self.caller,
            'tool': tool,
            'spec_sha256': hashlib.sha256(spec_text.encode('utf-8')).hexdigest() if isinstance(spec_text, str) else None,
            'outcome': outcome,
            'map_version': mapver.pin()['map_version'],
        }
        if detail:
            row['detail'] = detail
        os.makedirs(os.path.dirname(os.path.abspath(self.audit_path)), exist_ok=True)
        with open(self.audit_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')

    def call(self, tool, args=None):
        """Run one tool. Returns its result dict (always with map_version); raises Refused with the reason."""
        if not isinstance(args, (dict, type(None))):
            self._audit(str(tool), {}, 'refused', 'arguments must be an object')
            raise Refused('arguments must be an object')
        args = dict(args or {})
        fn = TOOLS.get(tool) if isinstance(tool, str) else None
        if fn is None:
            self._audit(str(tool), args, 'refused', 'unknown tool')
            raise Refused(f'unknown tool {tool!r}')
        extra = sorted(set(args) - set(fn['schema']))
        if extra:
            self._audit(tool, args, 'refused', 'unknown arguments')
            raise Refused(f'unknown arguments for {tool}: {", ".join(extra)}')
        try:
            res = fn['run'](self, args)
        except Refused as e:
            self._audit(tool, args, 'refused', str(e).splitlines()[0])
            raise
        except (build.SpecNotReady, build.DecisionMissing) as e:
            self._audit(tool, args, 'refused', str(e).splitlines()[0])
            raise Refused(str(e))
        except Exception as e:
            # Malformed input that got past the checks (for example a decisions file of the wrong shape): still
            # logged, and returned as a refusal so the server keeps running.
            self._audit(tool, args, 'error', type(e).__name__)
            raise Refused(f'{tool} failed: {type(e).__name__}: {e}')
        res['map_version'] = mapver.pin()['map_version']
        self._audit(tool, args, 'ok', res.get('run_id'))
        return res

    # ---- tools -------------------------------------------------------------------------------------------------
    def check_spec(self, args):
        spec = _yaml(args.get('spec'), 'spec')
        probs = specmodel.validate(spec)
        return {'valid': not probs, 'problems': probs,
                'unsure': [{'record': r, 'field': f, 'reason': why} for r, f, why in specmodel.unsure(spec)]}

    def resolve(self, args):
        spec = _yaml(args.get('spec'), 'spec')
        decisions = _yaml(args.get('decisions'), 'decisions', required=False)
        _ready(spec)
        if spec.get('direction') == 'inbound':
            from . import inbound
            try:
                name, op = inbound.operation(spec)
                binding = inbound.bind(spec, op, decisions)
            except inbound.LoadRefused as e:
                raise Refused(str(e))
            return {'operation': name, 'binding': {slot: {'field': fid, 'path': op['slots'][slot]['path'], 'transform': ops}
                                                   for slot, (fid, ops) in binding.items()}}
        mapping, _ = build.resolved_mapping(spec, decisions, label=spec.get('spec_id', 'spec'))
        from . import resolve as resolve_mod, security
        out = {'summary': resolve_mod.summary(mapping)}
        try:
            build.annotate_security(mapping, security.design(spec, mapping, decisions, build.report_name(spec)))
        except security.SecurityIncomplete as e:
            out['security_gaps'] = str(e).splitlines()[1:]   # resolving still works; compile will refuse until these close
        signoff = _yaml(args.get('signoff'), 'signoff', required=False)
        gaps = minimise.sensitive(mapping, signoff)            # INT-016: compile refuses these until the sign-off lists them
        if gaps:
            out['signoff_gaps'] = gaps
        out['mapping'] = mapping
        return out

    def pick_pattern(self, args):
        spec = _yaml(args.get('spec'), 'spec')
        _ready(spec)
        kb = build.load(os.path.join(ENGINE, 'knowledge', 'patterns.yaml'))
        pat = pattern.choose(spec, kb)
        return {'primary': pat['primary'], 'add_ons': pat['add_ons'], 'alternatives': pat['alternatives'],
                'rule_no': pat['rule_no'], 'rule': pat['rule'], 'why': pat['why'], 'facts': pat['facts']}

    def compile(self, args):
        spec_text = args.get('spec')
        spec = _yaml(spec_text, 'spec')
        dec_text = args.get('decisions') or ''
        _yaml(dec_text, 'decisions', required=False)
        signoff_text = args.get('signoff') or ''
        _yaml(signoff_text, 'signoff', required=False)
        _ready(spec)
        if spec.get('direction') == 'inbound':
            from . import inbound
            try:
                inbound.bind(spec, inbound.operation(spec)[1], _yaml(dec_text, 'decisions', required=False))
            except inbound.LoadRefused as e:
                raise Refused(str(e))
        else:
            build.resolved_mapping(spec, _yaml(dec_text, 'decisions', required=False), label=spec.get('spec_id', 'spec'))
        run_id = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
        folder = os.path.join(self.workspace, run_id)
        os.makedirs(folder)
        with open(os.path.join(folder, 'spec.yaml'), 'w', encoding='utf-8') as f:
            f.write(spec_text)
        if dec_text:
            with open(os.path.join(folder, 'decisions.yaml'), 'w', encoding='utf-8') as f:
                f.write(dec_text)
        signoff_doc = _yaml(signoff_text, 'signoff', required=False)
        if signoff_doc.get('sensitive_optional'):
            # Only the INT-016 agreement is taken from the caller. Signatures and the mapping hash never are, so a
            # compile run can never produce a folder the runtime treats as signed off (INT-015).
            with open(os.path.join(folder, 'signoff.yaml'), 'w', encoding='utf-8') as f:
                f.write(yaml.safe_dump({'sensitive_optional': signoff_doc['sensitive_optional']}))
        try:
            r = build.run(folder)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        files = sorted(os.path.relpath(os.path.join(d, n), r['out']) for d, _, ns in os.walk(r['out']) for n in ns)
        return {'run_id': run_id, 'result': {k: v for k, v in r.items() if k != 'out'}, 'out': r['out'], 'files': files}

    def validate_output(self, args):
        spec = _yaml(args.get('spec'), 'spec')
        output = args.get('output')
        if not isinstance(output, str):
            raise Refused('output must be the produced file as text')
        if len(output.encode('utf-8')) > MAX_TEXT:
            raise Refused(f'output is larger than {MAX_TEXT} bytes')
        _ready(spec)
        if args.get('decisions') is None or spec.get('direction') == 'inbound':
            return {'validation': validate_mod.validate(spec, output), 'minimisation': 'not checked: pass decisions to check it'}
        mapping, _ = build.resolved_mapping(spec, _yaml(args.get('decisions'), 'decisions', required=False), label=spec.get('spec_id', 'spec'))
        res = validate_mod.validate(spec, output, minimise.must_be_blank(mapping))
        return {'validation': res, 'minimisation': minimise.report(mapping.get('minimised', []), res)}


_SPEC = {'type': 'string', 'description': 'The Interface Spec Model spec, as YAML text (engine/schemas).'}
_DEC = {'type': 'string', 'description': 'Optional decisions.yaml text: transform maps, defaults, send reasons, test parameters.'}
_SIGNOFF = {'type': 'string', 'description': 'Optional signoff.yaml text. Only sensitive_optional is used: the special-category, bank or government id fields the integration sign-off agreed to send (INT-016). Signatures are never taken from a tool call.'}
TOOLS = {
    'check_spec': {'run': Session.check_spec, 'desc': 'Check a supplier spec against the Interface Spec Model and list fields marked unsure. Same as `python -m ie check-spec`.',
                   'schema': {'spec': _SPEC}, 'required': ['spec']},
    'resolve': {'run': Session.resolve, 'desc': 'Map each spec field to a Workday source (concept, column, transform) and link decision register entries. Returns what the build writes to out/mapping.yaml.',
                'schema': {'spec': _SPEC, 'decisions': _DEC, 'signoff': _SIGNOFF}, 'required': ['spec']},
    'pick_pattern': {'run': Session.pick_pattern, 'desc': 'Pick the Workday integration pattern (EIB, Core Connector, RaaS pull, ...) for a spec, with the rule and the reason.',
                     'schema': {'spec': _SPEC}, 'required': ['spec']},
    'compile': {'run': Session.compile, 'desc': "Run the full build into the caller's own workspace: report definition, XSLT, synthetic tests, FDD and TDD. Same as `python -m ie build`.",
                'schema': {'spec': _SPEC, 'decisions': _DEC, 'signoff': _SIGNOFF}, 'required': ['spec']},
    'validate_output': {'run': Session.validate_output, 'desc': 'Check a produced supplier file (CSV, fixed width, JSON or XML) against the spec. With decisions, also check that optional fields without a send reason are blank (INT-016).',
                        'schema': {'spec': _SPEC, 'output': {'type': 'string', 'description': 'The produced file as text.'}, 'decisions': _DEC}, 'required': ['spec', 'output']},
}


def tool_list():
    """MCP tools/list entries. All are read-only against the map; compile writes only to the caller's workspace."""
    return [{'name': n, 'description': t['desc'],
             'inputSchema': {'type': 'object', 'properties': t['schema'], 'required': t['required'], 'additionalProperties': False},
             'annotations': {'readOnlyHint': n != 'compile', 'destructiveHint': False, 'openWorldHint': False}}
            for n, t in TOOLS.items()]
