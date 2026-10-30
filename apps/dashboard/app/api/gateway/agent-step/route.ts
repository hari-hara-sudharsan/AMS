import { NextRequest, NextResponse } from 'next/server';
import { runOneAgent, type OptimizeFlags, type TagOverrides } from '@/lib/agent-exec';
import { isSimulationMode } from '@/lib/simulation/env';
import { simulateAgentStep } from '@/lib/simulation/agentStepSim';
import { AGENT_DOC_LIMITS } from '@/lib/agent-doc';
import { WORKFLOW, type SubAgentResult, type SubAgentSpec } from '@/lib/workflow';

export const maxDuration = 300;

interface AgentStepRequest {
  agentId: string;
  prompt: string;
  mode: 'unoptimized' | 'optimized';
  optimize: OptimizeFlags;
  priorOutputs: Record<string, string>;
  demo?: boolean;
  usecaseId?: string;
  /** Inline spec for uploaded ("Upload your agent") workflows — stateless. */
  spec?: unknown;
  /** ae.* attribution overrides for uploaded workflows. */
  tags?: unknown;
}

const SLUG_RE = /^[a-z0-9][a-z0-9-]{0,47}$/;

/**
 * Validate an inline spec from an uploaded workflow. Bounds every field and
 * fills internal defaults — the client never controls tier or cache behavior:
 * `noCache` is always forced true for inline specs (custom agents never touch
 * the semantic cache) and `expectedTier` is pinned to the internal default.
 */
function sanitizeInlineSpec(raw: unknown): SubAgentSpec | null {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return null;
  const o = raw as Record<string, unknown>;
  const id = typeof o.id === 'string' ? o.id : '';
  const label = typeof o.label === 'string' ? o.label.slice(0, AGENT_DOC_LIMITS.maxNameLen) : '';
  const systemPrompt = typeof o.systemPrompt === 'string' ? o.systemPrompt : '';
  if (!SLUG_RE.test(id) || !label.trim() || !systemPrompt.trim()) return null;
  if (systemPrompt.length > AGENT_DOC_LIMITS.maxSystemPromptLen) return null;
  const dependsOn = Array.isArray(o.dependsOn)
    ? o.dependsOn.filter((d): d is string => typeof d === 'string' && SLUG_RE.test(d)).slice(0, AGENT_DOC_LIMITS.maxAgents)
    : [];
  return {
    id,
    label: label.trim(),
    role: typeof o.role === 'string' ? o.role.slice(0, 80) : 'Workflow Agent',
    tool: typeof o.tool === 'string' ? o.tool.slice(0, 24) : 'llm',
    dependsOn,
    systemPrompt,
    expectedTier: 'tier-mid',
    noCache: true,
  };
}

function sanitizeTagOverrides(raw: unknown): TagOverrides | undefined {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return undefined;
  const o = raw as Record<string, unknown>;
  const pick = (key: string): string | undefined => {
    const v = o[key];
    if (typeof v !== 'string' || !v.trim()) return undefined;
    // Tag values live in "key:value" list entries — strip separators/whitespace.
    return v.trim().slice(0, AGENT_DOC_LIMITS.maxTagLen).replace(/[:\s,]+/g, '-');
  };
  const overrides: TagOverrides = {
    project: pick('project'),
    environment: pick('environment'),
    team: pick('team'),
    feature: pick('feature'),
  };
  return overrides.project || overrides.environment || overrides.team || overrides.feature
    ? overrides
    : undefined;
}

export async function POST(
  request: NextRequest,
): Promise<NextResponse<SubAgentResult | { error: string }>> {
  let body: AgentStepRequest;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 });
  }

  if (isSimulationMode()) {
    return NextResponse.json(simulateAgentStep(body) as unknown as SubAgentResult);
  }

  // Inline spec (uploaded workflow) takes precedence; otherwise resolve from
  // the built-in claims workflow. Inline specs are sanitized server-side and
  // can never enable caching or choose a tier.
  let spec: SubAgentSpec | undefined;
  let isCustom = false;
  if (body.spec != null) {
    const sanitized = sanitizeInlineSpec(body.spec);
    if (!sanitized) {
      return NextResponse.json({ error: 'invalid agent spec' }, { status: 400 });
    }
    spec = sanitized;
    isCustom = true;
  } else {
    spec = WORKFLOW.find((s) => s.id === body.agentId);
    if (!spec) {
      return NextResponse.json({ error: `unknown agentId: ${body.agentId}` }, { status: 400 });
    }
  }

  const optimize: OptimizeFlags = {
    routing: Boolean(body.optimize?.routing),
    // Semantic cache is never enabled for uploaded agents.
    cache: isCustom ? false : Boolean(body.optimize?.cache),
    compression: Boolean(body.optimize?.compression),
  };

  // NOTE: the playground project is intentionally NOT registered — playground/
  // sandbox runs are excluded from the project registry and platform metrics.
  // Every run carries PLAYGROUND_MARKER_TAG so economics ingestion skips it.

  // 'unoptimized' maps to 'baseline' mode (tier-high, no cache, no compression).
  const mode = body.mode === 'optimized' ? 'optimized' : 'baseline';

  const result = await runOneAgent(
    spec,
    (body.prompt || '').trim(),
    body.priorOutputs ?? {},
    mode,
    optimize,
    Boolean(body.demo),
    // Custom runs never hit the hardcoded property-water scenario branch.
    isCustom ? undefined : body.usecaseId,
    isCustom ? sanitizeTagOverrides(body.tags) : undefined,
  );

  return NextResponse.json(result);
}
