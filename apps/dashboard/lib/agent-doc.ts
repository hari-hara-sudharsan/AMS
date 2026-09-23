/**
 * "Upload your agent" document ingestion.
 *
 * Users upload a deliberately simple, business-level JSON document — project
 * name, tags, and a list of agents (name + description + optional
 * receivesFrom hand-offs). The only technical knob is an optional per-agent
 * `model`, and it is constrained to the frontier tier ("tier-high") — new
 * agents always start unoptimized on the frontier; the optimized run is what
 * routes them down. Every other technical setting (tools, cache/token
 * settings) is absent from this schema and unknown keys are rejected. The
 * normalizer (`toSubAgentSpecs`) silently fills every internal field the
 * existing playground pipeline requires; the real model tier for the optimized
 * run is decided at runtime by classify-then-pin routing.
 *
 * Custom agents NEVER use the semantic cache (`noCache: true` on every spec) —
 * cache behavior on arbitrary user content is not reliable enough to demo.
 */

import type { SubAgentSpec } from './workflow';
import type { TierKey } from './gateway';
import { generateSystemPrompt, generateSampleRequest } from './prompt-gen';

// ---------------------------------------------------------------------------
// Uploaded document shape (the COMPLETE user-facing schema)
// ---------------------------------------------------------------------------

export interface AgentDocAgent {
  name: string;
  description?: string;
  /** Names of agents whose output feeds this one. Defines the DAG. */
  receivesFrom?: string[];
  /**
   * Baseline model tier the agent runs on. Only the frontier tier is allowed
   * ("tier-high" / "high", case-insensitive) — new agents start unoptimized on
   * the frontier. Defaults to "tier-high" when omitted.
   */
  model?: string;
  /** Optional — used verbatim when present; otherwise we generate a verbose one. */
  systemPrompt?: string;
}

export interface AgentDoc {
  project: string;
  team?: string;
  feature?: string;
  environment?: string;
  description?: string;
  agents: AgentDocAgent[];
  sampleRequest?: string;
}

// ---------------------------------------------------------------------------
// Normalized form (internal)
// ---------------------------------------------------------------------------

export interface NormalizedAgent {
  id: string;
  name: string;
  description: string;
  receivesFrom: string[]; // agent names (validated)
  dependsOn: string[]; // agent ids
  /** Baseline tier — always "tier-high" (frontier); the optimized run routes down. */
  model: TierKey;
  /** User-supplied prompt, or undefined → generated at normalize time. */
  systemPrompt?: string;
}

export interface NormalizedAgentDoc {
  id: string;
  project: string;
  team: string;
  feature: string;
  environment: string;
  description: string;
  agents: NormalizedAgent[];
  sampleRequest: string;
  /** True when sampleRequest was generated rather than user-supplied. */
  generatedSampleRequest: boolean;
}

export type ParseResult =
  | { ok: true; doc: NormalizedAgentDoc }
  | { ok: false; errors: string[] };

// ---------------------------------------------------------------------------
// Limits (server + client)
// ---------------------------------------------------------------------------

export const AGENT_DOC_LIMITS = {
  maxAgents: 10,
  maxNameLen: 80,
  maxTagLen: 80,
  maxDescriptionLen: 500,
  maxSystemPromptLen: 8000,
  maxSampleRequestLen: 4000,
  maxDocChars: 32_000,
} as const;

const DOC_KEYS = new Set(['project', 'team', 'feature', 'environment', 'description', 'agents', 'sampleRequest']);
const AGENT_KEYS = new Set(['name', 'description', 'receivesFrom', 'model', 'systemPrompt']);

/** The only baseline model tier an uploaded agent may declare. */
const ALLOWED_AGENT_MODEL: TierKey = 'tier-high';
function normalizeAgentModel(raw: unknown): { ok: true; model: TierKey } | { ok: false } {
  if (raw == null) return { ok: true, model: ALLOWED_AGENT_MODEL };
  if (typeof raw !== 'string') return { ok: false };
  const m = raw.trim().toLowerCase();
  if (m === 'tier-high' || m === 'high') return { ok: true, model: 'tier-high' };
  return { ok: false };
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

export function slugify(name: string): string {
  return name
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function checkString(
  errors: string[],
  value: unknown,
  field: string,
  { required = false, maxLen }: { required?: boolean; maxLen: number },
): string {
  if (value == null || value === '') {
    if (required) errors.push(`"${field}" is required — add it to your document.`);
    return '';
  }
  if (typeof value !== 'string') {
    errors.push(`"${field}" must be text (got ${Array.isArray(value) ? 'a list' : typeof value}).`);
    return '';
  }
  if (value.trim() === '') {
    if (required) errors.push(`"${field}" is required — add it to your document.`);
    return '';
  }
  if (value.length > maxLen) {
    errors.push(`"${field}" is too long (${value.length} characters — max ${maxLen}).`);
    return value.slice(0, maxLen);
  }
  return value.trim();
}

/**
 * Kahn topological sort into parallel levels. Returns null when a cycle exists.
 * Works on anything with `id` + `dependsOn` (NormalizedAgent or SubAgentSpec).
 */
export function topoLevels<T extends { id: string; dependsOn: string[] }>(nodes: T[]): T[][] | null {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const indegree = new Map(nodes.map((n) => [n.id, 0]));
  for (const n of nodes) {
    for (const dep of n.dependsOn) {
      if (byId.has(dep)) indegree.set(n.id, (indegree.get(n.id) ?? 0) + 1);
    }
  }
  const levels: T[][] = [];
  let frontier = nodes.filter((n) => (indegree.get(n.id) ?? 0) === 0);
  const seen = new Set<string>();
  while (frontier.length > 0) {
    levels.push(frontier);
    for (const n of frontier) seen.add(n.id);
    const next: T[] = [];
    for (const n of nodes) {
      if (seen.has(n.id)) continue;
      let remaining = 0;
      for (const dep of n.dependsOn) {
        if (byId.has(dep) && !seen.has(dep)) remaining += 1;
      }
      if (remaining === 0 && !next.includes(n)) next.push(n);
    }
    frontier = next;
  }
  return seen.size === nodes.length ? levels : null;
}

// ---------------------------------------------------------------------------
// Parse + validate
// ---------------------------------------------------------------------------

/**
 * Validate an uploaded document (already JSON.parse'd) and normalize it.
 * Returns friendly, field-level error messages — never throws.
 */
export function parseAgentDoc(input: unknown): ParseResult {
  const errors: string[] = [];

  if (!isPlainObject(input)) {
    return { ok: false, errors: ['The document must be a JSON object like the sample file — download the sample to see the expected shape.'] };
  }

  for (const key of Object.keys(input)) {
    if (!DOC_KEYS.has(key)) {
      errors.push(`Unknown field "${key}" — the document only accepts: ${[...DOC_KEYS].join(', ')}. Technical settings (tiers, tools, caching) are handled automatically.`);
    }
  }

  const project = checkString(errors, input.project, 'project', { required: true, maxLen: AGENT_DOC_LIMITS.maxTagLen });
  const team = checkString(errors, input.team, 'team', { maxLen: AGENT_DOC_LIMITS.maxTagLen });
  const feature = checkString(errors, input.feature, 'feature', { maxLen: AGENT_DOC_LIMITS.maxTagLen });
  const environment = checkString(errors, input.environment, 'environment', { maxLen: AGENT_DOC_LIMITS.maxTagLen });
  const description = checkString(errors, input.description, 'description', { maxLen: AGENT_DOC_LIMITS.maxDescriptionLen });
  const sampleRequest = checkString(errors, input.sampleRequest, 'sampleRequest', { maxLen: AGENT_DOC_LIMITS.maxSampleRequestLen });

  if (!Array.isArray(input.agents) || input.agents.length === 0) {
    errors.push('"agents" must be a non-empty list — add at least one agent with a "name".');
    return { ok: false, errors };
  }
  if (input.agents.length > AGENT_DOC_LIMITS.maxAgents) {
    errors.push(`Too many agents (${input.agents.length}) — the playground supports up to ${AGENT_DOC_LIMITS.maxAgents}.`);
    return { ok: false, errors };
  }

  // First pass: per-agent field validation
  const rawAgents: { name: string; description: string; receivesFrom: string[]; model: TierKey; systemPrompt?: string }[] = [];
  input.agents.forEach((a, i) => {
    const label = `agents[${i}]`;
    if (!isPlainObject(a)) {
      errors.push(`${label} must be an object with at least a "name".`);
      return;
    }
    for (const key of Object.keys(a)) {
      if (!AGENT_KEYS.has(key)) {
        errors.push(`Unknown field "${key}" on ${label} — agents only accept: ${[...AGENT_KEYS].join(', ')}.`);
      }
    }
    const name = checkString(errors, a.name, `${label}.name`, { required: true, maxLen: AGENT_DOC_LIMITS.maxNameLen });
    const desc = checkString(errors, a.description, `${label}.description`, { maxLen: AGENT_DOC_LIMITS.maxDescriptionLen });
    const prompt = checkString(errors, a.systemPrompt, `${label}.systemPrompt`, { maxLen: AGENT_DOC_LIMITS.maxSystemPromptLen });
    const modelResult = normalizeAgentModel(a.model);
    if (!modelResult.ok) {
      errors.push(`${label}.model "${String(a.model)}" is not supported — agents run unoptimized on the frontier tier, so "model" must be "tier-high".`);
    }
    let receivesFrom: string[] = [];
    if (a.receivesFrom != null) {
      if (!Array.isArray(a.receivesFrom) || a.receivesFrom.some((r) => typeof r !== 'string')) {
        errors.push(`${label}.receivesFrom must be a list of agent names.`);
      } else {
        receivesFrom = (a.receivesFrom as string[]).map((r) => r.trim()).filter(Boolean);
      }
    }
    if (name) {
      rawAgents.push({
        name,
        description: desc,
        receivesFrom,
        model: modelResult.ok ? modelResult.model : ALLOWED_AGENT_MODEL,
        systemPrompt: prompt || undefined,
      });
    }
  });

  if (errors.length > 0) return { ok: false, errors };

  // Unique names / ids
  const idByName = new Map<string, string>();
  for (const a of rawAgents) {
    const id = slugify(a.name);
    if (!id) {
      errors.push(`Agent name "${a.name}" must contain at least one letter or number.`);
      continue;
    }
    const clash = [...idByName.entries()].find(([, existing]) => existing === id);
    if (clash) {
      errors.push(`Agent names "${clash[0]}" and "${a.name}" are too similar — each agent needs a distinct name.`);
      continue;
    }
    idByName.set(a.name, id);
  }
  if (errors.length > 0) return { ok: false, errors };

  // receivesFrom references (exact name, case-insensitive fallback)
  const nameLookup = new Map<string, string>(); // lowercased name -> canonical name
  for (const a of rawAgents) nameLookup.set(a.name.toLowerCase(), a.name);

  const noEdgesAtAll = rawAgents.every((a) => a.receivesFrom.length === 0);

  const agents: NormalizedAgent[] = rawAgents.map((a, i) => {
    let receivesFrom = a.receivesFrom.map((r) => {
      const canonical = nameLookup.get(r.toLowerCase());
      if (!canonical) {
        errors.push(`"${a.name}" receives from "${r}", but no agent with that name exists in the document.`);
        return r;
      }
      if (canonical === a.name) {
        errors.push(`"${a.name}" cannot receive from itself.`);
      }
      return canonical;
    });
    // No hand-offs anywhere → default to a sequential chain in file order.
    if (noEdgesAtAll && i > 0) receivesFrom = [rawAgents[i - 1].name];
    return {
      id: idByName.get(a.name) as string,
      name: a.name,
      description: a.description,
      receivesFrom,
      dependsOn: receivesFrom.map((n) => idByName.get(n) ?? slugify(n)),
      model: a.model,
      systemPrompt: a.systemPrompt,
    };
  });

  if (errors.length > 0) return { ok: false, errors };

  if (topoLevels(agents) === null) {
    errors.push('The agent hand-offs form a loop — "receivesFrom" links must flow in one direction (no cycles).');
    return { ok: false, errors };
  }

  const doc: NormalizedAgentDoc = {
    id: slugify(project) || 'custom-workflow',
    project,
    team: team || 'platform',
    feature: feature || `${slugify(project)}-workflow`,
    environment: environment || 'demo',
    description,
    agents,
    sampleRequest: '', // filled below (needs the doc itself)
    generatedSampleRequest: !sampleRequest,
  };
  doc.sampleRequest = sampleRequest || generateSampleRequest(doc);

  return { ok: true, doc };
}

/** Parse a raw JSON string (file/paste) with size + syntax checks. */
export function parseAgentDocJson(raw: string): ParseResult {
  if (raw.length > AGENT_DOC_LIMITS.maxDocChars) {
    return { ok: false, errors: [`Document is too large (${raw.length.toLocaleString()} characters — max ${AGENT_DOC_LIMITS.maxDocChars.toLocaleString()}).`] };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch (e) {
    return { ok: false, errors: [`Not valid JSON: ${e instanceof Error ? e.message : 'parse error'}.`] };
  }
  return parseAgentDoc(parsed);
}

/** Parse a raw YAML string with size + syntax checks, then funnel into parseAgentDoc. */
export function parseAgentDocYaml(raw: string): ParseResult {
  if (raw.length > AGENT_DOC_LIMITS.maxDocChars) {
    return { ok: false, errors: [`Document is too large (${raw.length.toLocaleString()} characters — max ${AGENT_DOC_LIMITS.maxDocChars.toLocaleString()}).`] };
  }
  let parsed: unknown;
  try {
    // Dynamic import kept sync via require — js-yaml is CommonJS-compatible.
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const yaml = require('js-yaml') as { load: (s: string) => unknown };
    parsed = yaml.load(raw);
  } catch (e) {
    return { ok: false, errors: [`Not valid YAML: ${e instanceof Error ? e.message : 'parse error'}.`] };
  }
  return parseAgentDoc(parsed);
}

/**
 * Auto-detect format: tries JSON first (faster, stricter), then YAML.
 * Use for file upload / textarea inputs that accept both .json and .yaml/.yml.
 */
export function parseAgentDocAuto(raw: string): ParseResult {
  const trimmed = raw.trimStart();
  // JSON must start with { or [ — anything else is definitely YAML.
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    const jsonResult = parseAgentDocJson(raw);
    if (jsonResult.ok) return jsonResult;
    // If it looked like JSON but failed validation, try YAML before giving up.
    const yamlResult = parseAgentDocYaml(raw);
    return yamlResult.ok ? yamlResult : jsonResult;
  }
  return parseAgentDocYaml(raw);
}

// ---------------------------------------------------------------------------
// Normalizer → internal SubAgentSpec[] (fills internal-only fields silently)
// ---------------------------------------------------------------------------

/** Infer the tool badge from the description — cosmetic only, never user-supplied. */
function inferTool(description: string): string {
  const d = description.toLowerCase();
  if (/search|look ?up|retriev|fetch|knowledge base|database|query/.test(d)) return 'retrieval';
  if (/classif|triage|rout|categor|prioriti/.test(d)) return 'classifier';
  if (/writ|draft|generat|compos|reply|respond/.test(d)) return 'generator';
  if (/summar|report|digest|aggregat/.test(d)) return 'summarizer';
  if (/review|check|valid|verif|audit|approv/.test(d)) return 'reviewer';
  return 'llm';
}

function shortRole(agent: NormalizedAgent): string {
  if (!agent.description) return 'Workflow Agent';
  const first = agent.description.split(/[.;\n]/)[0].trim();
  return first.length > 44 ? `${first.slice(0, 44)}…` : first || 'Workflow Agent';
}

/**
 * Convert a normalized doc into pipeline-ready specs. All technical fields
 * here are internal defaults — they are never read from the uploaded JSON.
 * The runtime tier comes from classify-then-pin; `expectedTier` is only the
 * offline demo fallback hint. Semantic cache is hard-disabled per spec.
 */
export function toSubAgentSpecs(doc: NormalizedAgentDoc): SubAgentSpec[] {
  return doc.agents.map((agent) => ({
    id: agent.id,
    label: agent.name,
    role: shortRole(agent),
    tool: inferTool(agent.description),
    dependsOn: agent.dependsOn,
    systemPrompt: agent.systemPrompt ?? generateSystemPrompt(agent, doc),
    expectedTier: 'tier-mid',
    noCache: true,
  }));
}

/** True when this agent's prompt will be auto-generated (none supplied). */
export function usesGeneratedPrompt(agent: NormalizedAgent): boolean {
  return !agent.systemPrompt;
}

// ---------------------------------------------------------------------------
// Sample document (downloadable)
// ---------------------------------------------------------------------------

export const SAMPLE_AGENT_DOC: AgentDoc = {
  project: 'support-copilot',
  description: 'Customer support copilot that triages tickets, researches the KB, and drafts replies.',
  agents: [
    {
      name: 'Ticket Triage',
      description: 'reads the incoming support ticket and classifies its urgency and product area',
      model: 'tier-high',
    },
    {
      name: 'KB Researcher',
      description: 'searches the knowledge base for articles relevant to the classified ticket',
      receivesFrom: ['Ticket Triage'],
      model: 'tier-high',
    },
    {
      name: 'Reply Drafter',
      description: 'writes a friendly, accurate customer reply using the triage result and KB findings',
      receivesFrom: ['Ticket Triage', 'KB Researcher'],
      model: 'tier-high',
    },
  ],
  sampleRequest:
    'Customer writes: "Since this morning I can\'t log into the mobile app — it says my session expired and the reset-password email never arrives. I have a demo with my own client at 3pm and need access before then. Account: acme-corp, plan: Business."',
};

export const SAMPLE_AGENT_DOC_JSON = JSON.stringify(SAMPLE_AGENT_DOC, null, 2);
