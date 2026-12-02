// AI-004: the single command registry. Each file in commands/ declares one act command: its fields, examples and
// approval behaviour. build() turns the registry into everything that must agree with it:
//   generated/commands.mjs  the act input schema, a generated request validator and the examples, per command
//                           (the command modules in ../commands import them, so the engine validates from the registry)
//   generated/tools.json    the MCP tool definitions (JSON Schema 2020-12), one per command
//   generated/docs/*.md     the human documentation, one page per command and an index
// lint() names every command that breaks a rule. Nothing in generated/ is edited by hand: `node build.mjs --check`
// (CI) fails when a regeneration would change a file.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, '..', '..', '..');
export const MAX_FIELDS = 30;
const TYPES = new Set(['string', 'number', 'integer', 'boolean', 'date', 'array']);
const DATE = '^\\d{4}-\\d{2}-\\d{2}$';
const EMAIL = '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$';

export function loadRegistry(dir = path.join(HERE, 'commands')) {
  return fs.readdirSync(dir).sort().map((f) => {
    if (!f.endsWith('.json')) throw new Error(`commands/${f}: registry entries are .json files; rename or remove it.`);
    try { return { file: f, ...JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')) }; }
    catch (err) { throw new Error(`commands/${f}: not valid JSON (${err.message})`); }
  });
}

const countFields = (fields = []) => (Array.isArray(fields) ? fields : []).reduce((n, f) => n + 1 + (f.type === 'array' ? countFields(f.items) : 0), 0);
export const fileStem = (id) => id.replace('/', '.');
const ID = /^[a-z]+\/[a-z0-9_]+$/;
const NAME = /^[a-z_][a-z0-9_]*$/;
const ENUM_VALUE = /^[A-Za-z0-9_. -]+$/;
const FORMATS = new Set(['email']);
const NUMERIC = { minimum: ['number', 'integer'], maximum: ['number', 'integer'], max_length: ['string'], min_items: ['array'], max_items: ['array'] };
export const toolName = (id) => id.replace(/[^a-z0-9]+/gi, '_');

// ---------- lint ----------
// Rules (each failure names the command and the rule):
//   R1 at most MAX_FIELDS input fields (nested fields count)      R2 at least one example
//   R3 a declared approval behaviour (tier, approver, agent)       R4 every example passes the generated validator
//   R5 the tier matches security/autonomy/commands.csv             R6 known field types, unique names, a description each
//   R6 also: names are lower_snake_case, limits are numbers on a type they apply to, enums are plain text, the only
//      format is email, and an array declares its item fields
//   R7 the id is module/name, the file name matches it, the MCP tool name is unique and the implementation exists
export function lint(entries, { policyTiers = loadPolicyTiers() } = {}) {
  const problems = [];
  const bad = (e, rule, msg) => problems.push(`${e.id || e.file}: ${rule} ${msg}`);
  const tools = new Map();
  for (const e of entries) {
    const before = problems.length;
    if (typeof e.id !== 'string' || !ID.test(e.id)) bad(e, 'R7', `id ${e.id} must be module/name in lower case, as in security/autonomy/commands.csv.`);
    else if (tools.has(toolName(e.id))) bad(e, 'R7', `has the same MCP tool name (${toolName(e.id)}) as ${tools.get(toolName(e.id))}.`);
    else tools.set(toolName(e.id), e.id);
    const n = countFields(e.fields);
    if (n > MAX_FIELDS) bad(e, 'R1', `has ${n} input fields; the limit is ${MAX_FIELDS}. Split the command or move detail to a follow-up step.`);
    if (!Array.isArray(e.examples) || !e.examples.length) bad(e, 'R2', 'has no example. Add at least one under "examples".');
    const a = e.approval;
    if (!a || !a.tier || !a.approver || !a.agent) bad(e, 'R3', 'declares no approval behaviour. Add "approval" with tier, approver and agent.');
    else {
      const t = policyTiers.get(e.id);
      if (!t) bad(e, 'R5', 'is not in security/autonomy/commands.csv.');
      else if (t !== a.tier) bad(e, 'R5', `declares tier ${a.tier} but security/autonomy/commands.csv says ${t}.`);
      if (a.tier === 'rule_completed' && !a.rule) bad(e, 'R3', 'is rule_completed but names no rule.');
    }
    const walk = (fields, at) => {
      const seen = new Set();
      if (!Array.isArray(fields) || !fields.length) { bad(e, 'R6', `${at}: declares no fields.`); return; }
      for (const f of fields) {
        if (typeof f.name !== 'string' || !NAME.test(f.name) || seen.has(f.name)) bad(e, 'R6', `${at}: field name ${JSON.stringify(f.name)} is missing, repeated or not lower_snake_case.`);
        seen.add(f.name);
        if (!TYPES.has(f.type)) bad(e, 'R6', `${at}.${f.name}: unknown type ${f.type}.`);
        if (!f.description) bad(e, 'R6', `${at}.${f.name}: no description.`);
        for (const [k, types] of Object.entries(NUMERIC)) if (f[k] !== undefined) {
          if (!types.includes(f.type)) bad(e, 'R6', `${at}.${f.name}: ${k} does not apply to type ${f.type}.`);
          else if (typeof f[k] !== 'number' || !Number.isFinite(f[k]) || (k !== 'minimum' && k !== 'maximum' && (!Number.isInteger(f[k]) || f[k] < 0)))
            bad(e, 'R6', `${at}.${f.name}: ${k} must be a ${k.startsWith('m') && k !== 'minimum' && k !== 'maximum' ? 'whole number' : 'number'}.`);
        }
        if (f.format !== undefined && (f.type !== 'string' || !FORMATS.has(f.format))) bad(e, 'R6', `${at}.${f.name}: format ${f.format} is not supported (only email, on a string).`);
        if (f.enum !== undefined && (!Array.isArray(f.enum) || !f.enum.length || !f.enum.every((x) => typeof x === 'string' && ENUM_VALUE.test(x))))
          bad(e, 'R6', `${at}.${f.name}: enum must be a list of plain text values.`);
        if (f.type === 'array') walk(f.items, `${at}.${f.name}[]`);
        else if (f.items !== undefined) bad(e, 'R6', `${at}.${f.name}: items applies only to arrays.`);
      }
    };
    walk(e.fields, 'input');
    if (e.file && e.id && e.file !== `${fileStem(e.id)}.json`) bad(e, 'R7', `is in ${e.file}; name the file ${fileStem(e.id)}.json.`);
    if (!e.implementation || !fs.existsSync(path.join(ROOT, e.implementation))) bad(e, 'R7', `implementation ${e.implementation} does not exist.`);
    if (!problems.slice(before).some((p) => p.includes(': R6 ') || p.includes(': R7 id '))) {
      const validate = compileValidator(e);
      for (const [i, x] of (e.examples || []).entries()) {
        const errs = validate(x.input);
        if (errs.length) bad(e, 'R4', `example ${i + 1} (${x.title || x.use}) fails validation: ${errs.join('; ')}`);
      }
    }
  }
  return problems;
}

export function loadPolicyTiers(file = path.join(ROOT, 'security', 'autonomy', 'commands.csv')) {
  const [head, ...rows] = fs.readFileSync(file, 'utf8').trim().split(/\r?\n/);
  const cols = head.split(',');
  const ci = cols.indexOf('command_id'), ti = cols.indexOf('tier');
  return new Map(rows.map((r) => r.split(',')).map((c) => [c[ci], c[ti]]));
}

// ---------- schemas ----------
// The act engine's schema (its own small subset, with type 'date').
export function actSchema(fields) {
  const props = {}, required = [];
  for (const f of fields) {
    const s = { type: f.type };
    if (f.enum) s.enum = f.enum;
    for (const [k, v] of [['minimum', f.minimum], ['maximum', f.maximum], ['minItems', f.min_items], ['maxItems', f.max_items], ['maxLength', f.max_length], ['format', f.format]])
      if (v !== undefined) s[k] = v;
    if (f.type === 'array') s.items = actSchema(f.items);
    props[f.name] = s;
    if (f.required) required.push(f.name);
  }
  return { type: 'object', required, properties: props };
}

// Standard JSON Schema 2020-12 for the MCP tool definition.
export function jsonSchema(fields) {
  const props = {}, required = [];
  for (const f of fields) {
    const s = f.type === 'date' ? { type: 'string', format: 'date', pattern: DATE } : { type: f.type };
    if (f.description) s.description = f.description;
    if (f.enum) s.enum = f.enum;
    if (f.format && f.type !== 'date') s.format = f.format;
    for (const [k, v] of [['minimum', f.minimum], ['maximum', f.maximum], ['minItems', f.min_items], ['maxItems', f.max_items], ['maxLength', f.max_length]])
      if (v !== undefined) s[k] = v;
    if (f.type === 'array') s.items = jsonSchema(f.items);
    props[f.name] = s;
    if (f.required) required.push(f.name);
  }
  return { type: 'object', properties: props, required, additionalProperties: false };
}

// What a submit does under each SEC-002 tier, so no tool description claims more than the engine allows.
const TIER_TEXT = {
  human_only: () => 'A submit only files the request: a named person decides it, and nothing changes until they approve.',
  draft_only: () => 'A submit only files a draft: a person submits or decides it in the system.',
  rule_completed: (a) => `A submit is completed by rule ${a.rule} when it is in policy; anything else goes to a person to decide.`,
};

export function toolDefinition(e) {
  return {
    name: toolName(e.id),
    title: e.title,
    description: `${e.summary} ${e.description} Approval: ${e.approval.agent} ${TIER_TEXT[e.approval.tier]?.(e.approval) ?? ''} Call with mode "dry_run" first and show the person the preview; submit only after they say go ahead, with the dry_run_token and a fresh idempotency_key.`.replace(/  +/g, ' '),
    inputSchema: {
      $schema: 'https://json-schema.org/draft/2020-12/schema',
      type: 'object',
      properties: {
        mode: { type: 'string', enum: ['dry_run', 'submit'], description: 'dry_run previews the change; submit makes it.' },
        input: jsonSchema(e.fields),
        dry_run_token: { type: 'string', description: 'From the dry run; required to submit.' },
        idempotency_key: { type: 'string', minLength: 8, maxLength: 200, description: 'A new key per intended change; required to submit.' },
        rationale: { type: 'string', maxLength: 2000, description: 'Why, for the human reviewer.' },
      },
      required: ['mode', 'input'],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: true, openWorldHint: false },
    _meta: { command: e.id, module: e.module, tier: e.approval.tier, ...(e.approval.rule ? { rule: e.approval.rule } : {}) },
  };
}

// ---------- the validator (generated code) ----------
// Emits the body of a function (input) => string[] of errors, with the same messages as the engine's checks.
function validatorCode(fields, v, at, out, depth = 0) {
  const ind = '  '.repeat(depth + 1);
  const q = JSON.stringify;
  out.push(`${ind}if (!${v} || typeof ${v} !== 'object' || Array.isArray(${v})) { e.push(\`${at} must be an object\`); } else {`);
  for (const f of fields) if (f.required)
    out.push(`${ind}  if (${v}[${q(f.name)}] === undefined || ${v}[${q(f.name)}] === null || ${v}[${q(f.name)}] === '') e.push(\`${at}.${f.name} is required\`);`);
  out.push(`${ind}  for (const k of Object.keys(${v})) if (!${q(fields.map((f) => f.name))}.includes(k)) e.push(\`${at}.\${k} is not a field of this command\`);`);
  for (const f of fields) {
    const x = `${v}[${q(f.name)}]`, p = `${at}.${f.name}`;
    out.push(`${ind}  if (${x} !== undefined && ${x} !== null) {`);
    if (f.type === 'string') {
      out.push(`${ind}    if (typeof ${x} !== 'string') e.push(\`${p} must be a string\`);`);
      if (f.max_length !== undefined) out.push(`${ind}    else if (${x}.length > ${f.max_length}) e.push(\`${p} must be at most ${f.max_length} characters\`);`);
      if (f.format === 'email') out.push(`${ind}    else if (!/${EMAIL}/.test(${x})) e.push(\`${p} must be an email address\`);`);
    } else if (f.type === 'boolean') {
      out.push(`${ind}    if (typeof ${x} !== 'boolean') e.push(\`${p} must be a boolean\`);`);
    } else if (f.type === 'date') {
      out.push(`${ind}    if (typeof ${x} !== 'string' || !/${DATE}/.test(${x}) || Number.isNaN(Date.parse(${x})) || new Date(${x} + 'T00:00:00Z').toISOString().slice(0, 10) !== ${x}) e.push(\`${p} must be a date (YYYY-MM-DD)\`);`);
    } else if (f.type === 'number' || f.type === 'integer') {
      const intCheck = f.type === 'integer' ? ` || !Number.isInteger(${x})` : '';
      out.push(`${ind}    if (typeof ${x} !== 'number' || !Number.isFinite(${x})${intCheck}) e.push(\`${p} must be a ${f.type}\`);`);
      if (f.minimum !== undefined) out.push(`${ind}    else if (${x} < ${f.minimum}) e.push(\`${p} must be at least ${f.minimum}\`);`);
      if (f.maximum !== undefined) out.push(`${ind}    else if (${x} > ${f.maximum}) e.push(\`${p} must be at most ${f.maximum}\`);`);
    } else if (f.type === 'array') {
      out.push(`${ind}    if (!Array.isArray(${x})) e.push(\`${p} must be an array\`);`);
      out.push(`${ind}    else {`);
      if (f.min_items !== undefined) out.push(`${ind}      if (${x}.length < ${f.min_items}) e.push(\`${p} needs at least ${f.min_items} items\`);`);
      if (f.max_items !== undefined) out.push(`${ind}      if (${x}.length > ${f.max_items}) e.push(\`${p} takes at most ${f.max_items} items\`);`);
      const it = `x${depth}`;
      out.push(`${ind}      ${x}.forEach((${it}, i${depth}) => {`);
      validatorCode(f.items, it, `${p}[\${i${depth}}]`, out, depth + 3);
      out.push(`${ind}      });`);
      out.push(`${ind}    }`);
    }
    if (f.enum) out.push(`${ind}    if (!${q(f.enum)}.includes(${x})) e.push(\`${p} must be one of ${f.enum.join(', ')}\`);`);
    out.push(`${ind}  }`);
  }
  out.push(`${ind}}`);
}

// Generated code only ever holds lint-checked names, numbers and plain-text enum values; refuse anything else.
function assertSafe(fields) {
  for (const f of fields || []) {
    if (typeof f.name !== 'string' || !NAME.test(f.name)) throw new Error(`unsafe field name ${JSON.stringify(f.name)}`);
    for (const k of Object.keys(NUMERIC)) if (f[k] !== undefined && (typeof f[k] !== 'number' || !Number.isFinite(f[k]))) throw new Error(`${f.name}.${k} is not a number`);
    if (f.enum !== undefined && !(Array.isArray(f.enum) && f.enum.every((x) => typeof x === 'string' && ENUM_VALUE.test(x)))) throw new Error(`${f.name}.enum is not plain text`);
    if (f.type === 'array') { if (!Array.isArray(f.items)) throw new Error(`${f.name} has no items`); assertSafe(f.items); }
  }
}

export function validatorSource(e) {
  assertSafe(e.fields);
  const out = [];
  validatorCode(e.fields, 'input', 'input', out, 1);
  return `(input) => {\n    const e = [];\n${out.join('\n')}\n    return e;\n  }`;
}

export function compileValidator(e) {
  // eslint-disable-next-line no-new-func
  return new Function(`return ${validatorSource(e)};`)();
}

// ---------- docs ----------
function fieldRows(fields, prefix = '') {
  const rows = [];
  for (const f of fields) {
    const limits = [f.enum && `one of ${f.enum.map((x) => `\`${x}\``).join(', ')}`, f.format && f.format,
      f.minimum !== undefined && `≥ ${f.minimum}`, f.maximum !== undefined && `≤ ${f.maximum}`, f.max_length !== undefined && `≤ ${f.max_length} characters`,
      f.min_items !== undefined && `≥ ${f.min_items} items`, f.max_items !== undefined && `≤ ${f.max_items} items`].filter(Boolean).join('; ');
    rows.push(`| \`${prefix}${f.name}\` | ${f.type} | ${f.required ? 'yes' : ''} | ${limits} | ${f.description} |`);
    if (f.type === 'array') rows.push(...fieldRows(f.items, `${prefix}${f.name}[].`));
  }
  return rows;
}

export function docPage(e) {
  const a = e.approval;
  return [
    `# ${e.title} (\`${e.id}\`)`, '',
    '<!-- Generated by mcp/act/registry/build.mjs from the registry entry. Do not edit; edit the entry and rebuild. -->', '',
    `${e.summary} ${e.description}`, '',
    `- Module: ${e.module}`, `- MCP tool: \`${toolName(e.id)}\``,
    `- Registry entry: [commands/${fileStem(e.id)}.json](../../commands/${fileStem(e.id)}.json); implementation: \`${e.implementation}\``, '',
    '## Approval', '',
    `- Tier: \`${a.tier}\`${a.rule ? ` (rule ${a.rule})` : ''}, from security/autonomy/commands.csv.`,
    `- Who decides: ${a.approver}.`, `- Agents: ${a.agent}`, '',
    '## Input', '', '| Field | Type | Required | Limits | Meaning |', '|---|---|---|---|---|', ...fieldRows(e.fields), '',
    '## Examples', '',
    ...e.examples.flatMap((x) => [`**${x.title}**${x.use ? ` (${x.use.replace(/_/g, ' ')})` : ''}`, '', '```json', JSON.stringify(x.input, null, 2), '```', '']),
    '## How to call it', '',
    '1. `mode: "dry_run"` with the input. Show the person the summary, the diff and the route.',
    '2. Only after they say go ahead: `mode: "submit"` with the same input, the `dry_run_token` and a new `idempotency_key`.',
    '3. The contract (errors, replays, stale previews) is in [mcp/act/CONTRACT.md](../../../CONTRACT.md).', '',
  ].join('\n');
}

export function docIndex(entries) {
  return ['# Act commands', '',
    '<!-- Generated by mcp/act/registry/build.mjs. Do not edit. -->', '',
    'Every write command an agent or a person can call, generated from the registry (AI-004).', '',
    '| Command | Module | Tier | MCP tool | Fields |', '|---|---|---|---|---|',
    ...entries.map((e) => `| [${e.title}](${fileStem(e.id)}.md) (\`${e.id}\`) | ${e.module} | ${e.approval.tier} | \`${toolName(e.id)}\` | ${countFields(e.fields)} |`), ''].join('\n');
}

// ---------- build ----------
export function build(entries) {
  const files = {};
  const mod = ['// Generated by mcp/act/registry/build.mjs from mcp/act/registry/commands/*.json (AI-004). Do not edit.',
    '// The act input schema, the request validator and the examples of each registry command.', '',
    'export const REGISTRY = {'];
  for (const e of entries) {
    const ex = Object.fromEntries(e.examples.filter((x) => x.use).map((x) => [x.use, x.input]));
    mod.push(`  ${JSON.stringify(e.id)}: {`,
      `    input_schema: ${JSON.stringify(actSchema(e.fields))},`,
      `    validate: ${validatorSource(e)},`,
      `    examples: ${JSON.stringify(ex)},`,
      `    approval: ${JSON.stringify(e.approval)},`,
      '  },');
  }
  mod.push('};', '');
  files['commands.mjs'] = mod.join('\n');
  files['tools.json'] = JSON.stringify({ generated_by: 'mcp/act/registry/build.mjs', tools: entries.map(toolDefinition) }, null, 2) + '\n';
  files['docs/README.md'] = docIndex(entries);
  for (const e of entries) files[`docs/${fileStem(e.id)}.md`] = docPage(e);
  return files;
}
