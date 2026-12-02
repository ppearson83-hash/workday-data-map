// AI-005: the one OpenAPI 3.1 document and the one event catalogue, both generated from the command registry.
// docs/decisions/AI-005-api-and-events.md records the style choices. build.mjs writes generated/openapi.json and
// generated/events.json; `--check` fails CI when they are stale, and tools/openapi-lint lints the OpenAPI file.
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { HERE, ROOT, jsonSchema, toolName } from './registry.mjs';

export const API_VERSION = '1.0.0';            // the HTTP surface; the act contract inside it is act/1
export const CATALOGUE_VERSION = '1.0.0';      // bump the minor for a new event type, the major for a changed envelope
export const SOURCE = 'urn:tenant-atlas:core';
export const SYSTEM_EVENTS = path.join(HERE, 'events', 'system.json');

// The engine writes one event per submit, named <event_prefix>.<outcome> (mcp/act/engine.mjs).
export const OUTCOME_EVENTS = [
  ['drafted', 'draft_saved', 'An agent saved a draft; the person reviews and submits it themselves.'],
  ['submitted', 'awaiting_approval', 'The step was submitted and waits for a person to decide.'],
  ['completed', 'completed', 'The step completed: a rule approved it, or no approval was needed.'],
];

const dataSchema = (type, version) => `urn:tenant-atlas:events:${type}:v${version}`;

// The data of every command event: what the engine writes to event_log.payload for a submit.
const COMMAND_EVENT_DATA = {
  type: 'object', required: ['command', 'summary', 'tier'], additionalProperties: false,
  properties: {
    command: { type: 'string', description: 'The registry command id, such as psa/enter_time.' },
    summary: { type: 'string', description: 'The one line the person saw in the preview.' },
    tier: { type: 'string', enum: ['draft_only', 'human_only', 'rule_completed'], description: 'The SEC-002 tier.' },
    rule: { type: ['object', 'null'], description: 'The rule that judged the step (id, version, verdict, reasons), for rule_completed commands.' },
    approver: { type: ['object', 'null'], description: 'Who decides next (role, person_id), when a person must.' },
    completed_by: { type: ['object', 'null'], description: 'Set when a rule completed the step: kind rule, rule_id, rule_version.' },
  },
};

/** The CloudEvents 1.0 envelope every event is delivered in (GET /events). */
export const ENVELOPE = {
  type: 'object',
  description: 'CloudEvents 1.0, structured JSON mode. Extension attributes carry the business date, the actor and the causal chain.',
  required: ['specversion', 'id', 'source', 'type', 'time', 'datacontenttype', 'data'],
  additionalProperties: false,
  properties: {
    specversion: { const: '1.0' },
    id: { type: 'string', pattern: '^[0-9]+$', description: 'The event_log id. To read on, use the page\'s next_cursor, not this id.' },
    source: { const: SOURCE },
    type: { type: 'string', description: 'The event type from the catalogue, such as time_entry.completed.' },
    subject: { type: 'string', description: 'What the event is about: <subject_type>/<subject_id>, such as employment/<uuid>.' },
    time: { type: 'string', format: 'date-time', description: 'When the database recorded the event (transaction time).' },
    datacontenttype: { const: 'application/json' },
    dataschema: { type: 'string', description: 'urn:tenant-atlas:events:<type>:v<version>: the catalogue entry for the data. Absent for a type the catalogue does not list.' },
    effectivedate: { type: 'string', format: 'date', description: 'The business date the change takes effect (event_log.effective_date).' },
    actortype: { enum: ['person', 'agent', 'service', 'system'], description: 'agent when an agent acted for the person (SEC-001), service for an unattended job, system for a migration or seed with no actor.' },
    actorid: { type: 'string', description: 'The person id, or the service account name.' },
    viaagent: { type: 'string', description: 'The agent that acted for the person, when actortype is agent.' },
    causationid: { type: 'string', description: 'The event that caused this one (event_log.parent_event_id).' },
    correctsid: { type: 'string', description: 'The event this one corrects.' },
    rescindsid: { type: 'string', description: 'The event this one rescinds.' },
    bpinstanceid: { type: 'string', description: 'The business process instance, when the event belongs to one.' },
    ruleid: { type: 'string', description: 'The rule that completed the step, when a rule did (event_log.rule_id). Only the act engine can set it.' },
    ruleversion: { type: 'string', description: 'The version of that rule.' },
    data: { type: 'object', description: 'The event data; its shape is the catalogue entry named by dataschema.' },
  },
};

async function commandModules(entries) {
  const out = {};
  for (const e of entries) out[e.id] = (await import(pathToFileURL(path.join(ROOT, e.implementation)).href)).default;
  return out;
}

/** The event catalogue: every command event (from the registry) and every system-emitted event. */
export async function buildEvents(entries, { modules, system } = {}) {
  modules ??= await commandModules(entries);
  system ??= JSON.parse(fs.readFileSync(SYSTEM_EVENTS, 'utf8'));
  const events = [];
  for (const e of entries) {
    const m = modules[e.id];
    if (!m?.event_prefix) throw new Error(`${e.id}: the implementation declares no event_prefix`);
    const valid = e.examples.find((x) => x.use === 'valid') || e.examples[0];
    for (const [suffix, status, when] of OUTCOME_EVENTS) {
      // Only a rule completes a step at submit; only draft_only and human_only commands save an agent's draft.
      if (suffix === 'completed' && e.approval.tier !== 'rule_completed') continue;
      if (suffix === 'drafted' && e.approval.tier === 'rule_completed') continue;
      const type = `${m.event_prefix}.${suffix}`;
      events.push({
        type, version: 1, emitted_by: 'command', command: e.id, status,
        description: `${e.title}: ${when}`,
        dataschema: dataSchema(type, 1), data_schema: COMMAND_EVENT_DATA,
        example: { command: e.id, summary: `${e.title}: ${valid.title}`, tier: e.approval.tier,
                   ...(e.approval.rule ? { rule: { id: e.approval.rule, version: 1, verdict: suffix === 'completed' ? 'approve' : 'route' } } : {}) },
      });
    }
  }
  const seen = new Set(events.map((x) => x.type));
  for (const s of system) {
    if (seen.has(s.type)) throw new Error(`events/system.json: ${s.type} is also a command event`);
    for (const k of ['type', 'version', 'emitted_by', 'subject_type', 'description', 'example'])
      if (s[k] === undefined) throw new Error(`events/system.json: ${s.type || '?'} has no ${k}`);
    seen.add(s.type);
    events.push({ ...s, emitted_by: 'system', system: s.emitted_by, dataschema: dataSchema(s.type, s.version),
                  data_schema: s.data_schema || { type: 'object' } });
  }
  events.sort((a, b) => a.type.localeCompare(b.type));
  return { catalogue: 'tenant-atlas-events', version: CATALOGUE_VERSION, envelope: 'CloudEvents 1.0 (structured JSON)',
           envelope_schema: ENVELOPE, replay: 'GET /events?after=<cursor>&limit=<n>', events,
           note: 'Command events (<prefix>.drafted, .submitted, .completed) are written only by the act engine; core 0037 refuses them from a signed-in session or a service account.' };
}

const ref = (name) => ({ $ref: `#/components/schemas/${name}` });
const json = (schema) => ({ 'application/json': { schema } });
const errorResponse = (description) => ({ description, content: json(ref('Error')) });

/** The OpenAPI 3.1 document. */
export function buildOpenApi(entries) {
  const paths = {}, schemas = {};
  for (const e of [...entries].sort((a, b) => a.id.localeCompare(b.id))) {
    const [mod, name] = e.id.split('/');
    const Input = `${toolName(e.id)}_input`.replace(/(^|_)([a-z])/g, (_, __, c) => c.toUpperCase());
    schemas[Input] = { ...jsonSchema(e.fields), description: `Input of ${e.id}: ${e.summary}` };
    const examples = Object.fromEntries(e.examples.map((x, i) => [`${x.use || 'example'}_${i + 1}`, { summary: x.title, value: { input: x.input } }]));
    const tier = `Tier ${e.approval.tier}${e.approval.rule ? ` (rule ${e.approval.rule})` : ''}. ${e.approval.agent} Approver: ${e.approval.approver}.`;
    paths[`/commands/${mod}/${name}/dry-run`] = { post: {
      operationId: `${toolName(e.id)}_dry_run`, tags: [mod], summary: `Preview: ${e.title}`,
      description: `${e.description}\n\nNothing is written. Returns the diff, the routing and a single-use token for submit. ${tier}`,
      security: [{ signIn: [] }],
      requestBody: { required: true, content: { 'application/json': { schema: { type: 'object', required: ['input'], additionalProperties: false,
        properties: { input: ref(Input), rationale: { type: 'string', maxLength: 2000, description: 'Why an agent proposes this, for the person.' } } }, examples } } },
      responses: { 200: { description: 'The preview.', content: json(ref('DryRunResponse')) },
                   400: errorResponse('INPUT_INVALID, WRITE_NOT_DECLARED or CEILING_EXCEEDED.'),
                   401: errorResponse('NOT_SIGNED_IN.'), 403: errorResponse('NOT_AUTHORIZED, AUTONOMY_OFF or an agent limit.'),
                   404: errorResponse('UNKNOWN_COMMAND.'), 409: errorResponse('NO_OTHER_APPROVER.') } } };
    paths[`/commands/${mod}/${name}/submit`] = { post: {
      operationId: `${toolName(e.id)}_submit`, tags: [mod], summary: `Submit: ${e.title}`,
      description: `Submits the previewed change, only after the person says go ahead. The same input and the dry-run token are required; a replay with the same idempotency key returns the first answer. ${tier}`,
      security: [{ signIn: [] }],
      requestBody: { required: true, content: json({ type: 'object', required: ['input', 'dry_run_token', 'idempotency_key'], additionalProperties: false,
        properties: { input: ref(Input), dry_run_token: { type: 'string', description: 'From the dry-run of this input.' },
                      idempotency_key: { type: 'string', minLength: 8, maxLength: 200, description: '8 to 200 characters, unique per intended change. A retry with the same key returns the first answer.' },
                      rationale: { type: 'string', maxLength: 2000 } } }) },
      responses: { 200: { description: 'Completed, waiting for approval, or saved as a draft.', content: json(ref('SubmitResponse')) },
                   400: errorResponse('INPUT_INVALID, WRITE_NOT_DECLARED, CEILING_EXCEEDED, TOKEN_MISSING, TOKEN_INPUT_MISMATCH or IDEMPOTENCY_KEY_MISSING.'),
                   401: errorResponse('NOT_SIGNED_IN.'), 403: errorResponse('NOT_AUTHORIZED, TOKEN_INVALID, AUTONOMY_OFF or an agent limit.'),
                   404: errorResponse('UNKNOWN_COMMAND.'),
                   409: errorResponse('STALE_DIFF, TOKEN_USED, TOKEN_EXPIRED, IDEMPOTENCY_CONFLICT or NO_OTHER_APPROVER.') } } };
  }
  paths['/commands/request-human'] = { post: {
    operationId: 'act_request_human', tags: ['act'], summary: 'Ask a person to review a rule decision',
    description: 'The person a rule completed a step for asks a named person to look at it again. Opens a review task.',
    security: [{ signIn: [] }],
    requestBody: { required: true, content: json({ type: 'object', required: ['event_id'], additionalProperties: false,
      properties: { event_id: { type: 'integer', minimum: 1 }, reason: { type: 'string', maxLength: 500 } } }) },
    responses: { 200: { description: 'The review task.', content: json({ type: 'object', properties: {
      status: { const: 'awaiting_review' }, task_id: { type: 'string' }, event_id: { type: 'integer' } } }) },
                 401: errorResponse('NOT_SIGNED_IN.'), 403: errorResponse('NOT_REQUESTER.'),
                 404: errorResponse('EVENT_NOT_FOUND.'), 409: errorResponse('NOT_RULE_DECISION.') } } };
  paths['/events'] = { get: {
    operationId: 'list_events', tags: ['events'], summary: 'Read events after a cursor',
    description: 'Events the signed-in person may see, after the cursor, from transactions that have finished: a late commit always comes after the cursor, never behind it. Reading the same cursor again returns the same events in the same order. Start with after=0; pass next_cursor to continue.',
    security: [{ signIn: [] }],
    parameters: [
      { name: 'after', in: 'query', required: false, description: 'The cursor: next_cursor from the last page (0 for the start). Opaque.', schema: { type: 'string', pattern: '^(0|[0-9]{1,20}-[0-9]{1,18})$', default: '0' } },
      { name: 'limit', in: 'query', required: false, description: 'At most this many events (1 to 500).', schema: { type: 'integer', minimum: 1, maximum: 500, default: 100 } },
      { name: 'type', in: 'query', required: false, description: 'Only events of these types (comma-separated).', schema: { type: 'string' } },
    ],
    responses: { 200: { description: 'A page of events.', content: json(ref('EventPage')) },
                 400: errorResponse('INPUT_INVALID: a cursor or limit out of range.'), 401: errorResponse('NOT_SIGNED_IN.') } } };
  paths['/catalog/tables'] = { get: {
    operationId: 'list_catalog', tags: ['catalog'], summary: 'List the tables and write commands',
    description: 'Every table of the target system with how many of its columns the caller may see, and every write command with its routing (AI-010).',
    security: [{ signIn: [] }],
    responses: { 200: { description: 'The catalogue.', content: json({ type: 'object' }) }, 401: errorResponse('NOT_SIGNED_IN.') } } };
  paths['/catalog/tables/{table}'] = { get: {
    operationId: 'describe_table', tags: ['catalog'], summary: 'Describe one table',
    description: 'Comments, the columns the caller may see with their classes, keys, effective dating, Workday source and the commands that write it (AI-010).',
    security: [{ signIn: [] }],
    parameters: [{ name: 'table', in: 'path', required: true, description: 'Table name, optionally schema-qualified.', schema: { type: 'string', pattern: '^([a-z_][a-z0-9_]*\\.)?[a-z_][a-z0-9_]*$' } }],
    responses: { 200: { description: 'The table.', content: json({ type: 'object' }) }, 401: errorResponse('NOT_SIGNED_IN.'),
                 404: errorResponse('NOT_FOUND.') } } };

  Object.assign(schemas, {
    Error: { type: 'object', required: ['error'], properties: { error: { type: 'object', required: ['code', 'message'], properties: {
      code: { type: 'string', description: 'One of the act/1 error codes (mcp/act/CONTRACT.md section 5).' }, message: { type: 'string' } } } } },
    Routing: { type: 'object', properties: { outcome: { enum: ['completed', 'awaiting_approval', 'draft_saved'] }, requires_approval: { type: 'boolean' },
      rule: { type: ['object', 'null'] }, approver: { type: ['object', 'null'] } } },
    DryRunResponse: { type: 'object', required: ['contract', 'mode', 'command', 'tier', 'diff', 'routing', 'dry_run_token'], properties: {
      contract: { const: 'act/1' }, mode: { const: 'dry_run' }, command: { type: 'string' }, tier: { type: 'string' }, summary: { type: 'string' },
      diff: { type: 'array', items: { type: 'object' } }, routing: ref('Routing'), warnings: { type: 'array', items: { type: 'object' } },
      actor: { type: 'object' }, dry_run_token: { type: 'string' }, expires_at: { type: 'string', format: 'date-time' },
      next: { type: 'string', description: 'What to do next, in words for the person.' } } },
    SubmitResponse: { type: 'object', required: ['contract', 'mode', 'command', 'status', 'requires_approval', 'event_id'], properties: {
      contract: { const: 'act/1' }, mode: { const: 'submit' }, command: { type: 'string' }, tier: { type: 'string' },
      status: { enum: ['completed', 'awaiting_approval', 'draft_saved'] }, requires_approval: { type: 'boolean' },
      event_id: { type: 'integer', description: 'The event this submit wrote; it appears in GET /events with this id.' },
      bp_instance_id: { type: 'string' }, task_id: { type: ['string', 'null'] }, actor: { type: 'object' }, completed_by: { type: ['object', 'null'] },
      next_step: { type: ['object', 'null'] }, summary: { type: 'string' }, applied: { type: 'boolean' }, warnings: { type: 'array', items: { type: 'object' } },
      replayed: { type: 'boolean' } } },
    CloudEvent: ENVELOPE,
    EventPage: { type: 'object', required: ['events', 'next_cursor'], properties: {
      events: { type: 'array', items: ref('CloudEvent') },
      next_cursor: { type: 'string', pattern: '^(0|[0-9]{1,20}-[0-9]{1,18})$', description: 'Pass as after= to read on; the same as after when there are no newer events.' } } },
  });

  return {
    openapi: '3.1.0',
    info: { title: 'Tenant Atlas target system API', version: API_VERSION,
      description: 'Generated from the command registry (mcp/act/registry) by mcp/act/registry/build.mjs; do not edit. Writes are commands that follow the act/1 contract (dry-run, then submit with the token and an idempotency key); every change is an event, read back in order from GET /events. The reference engine (mcp/act/engine.mjs) returns every answer as a body with contract act/1; an error is {contract, error: {code, message, detail}}, and the HTTP statuses here are the mapping an HTTP adapter applies to those codes. Decision record: docs/decisions/AI-005-api-and-events.md.',
      license: { name: 'Apache-2.0', identifier: 'Apache-2.0' } },
    servers: [{ url: 'https://api.tenant-atlas.invalid/v1', description: 'Placeholder: each deployment serves the API at its own address.' }],
    tags: [...new Set(entries.map((e) => e.id.split('/')[0]))].sort().map((m) => ({ name: m, description: `${m.toUpperCase()} commands.` }))
      .concat([{ name: 'act', description: 'The act/1 write contract.' }, { name: 'events', description: 'The event stream.' },
               { name: 'catalog', description: 'The system describes itself (AI-010).' }]),
    paths,
    components: {
      securitySchemes: { signIn: { type: 'http', scheme: 'bearer', bearerFormat: 'JWT',
        description: 'The signed-in person\'s token. An agent acting for the person sends the same token; the tool layer adds the via_agent claim (SEC-001).' } },
      schemas,
    },
  };
}

/** Both generated files, as { relative path: text }. */
export async function buildApi(entries) {
  const stable = (v) => `${JSON.stringify(v, null, 2)}\n`;
  return { 'openapi.json': stable(buildOpenApi(entries)), 'events.json': stable(await buildEvents(entries)) };
}
