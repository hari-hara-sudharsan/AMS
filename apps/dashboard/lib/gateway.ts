/**
 * Shared LiteLLM gateway helpers used by the playground API routes
 * (`/api/gateway/generate` and `/api/gateway/workflow`).
 *
 * Keeps tier→model mapping, pricing, token/cost parsing and the offline demo
 * fallback in one place so the single-call generate route and the multi-agent
 * workflow route stay consistent.
 */

export type TierKey = 'tier-high' | 'tier-mid' | 'tier-low';

/** Maps tier aliases to the concrete gateway model names. */
export const TIER_MODEL: Record<TierKey, string> = {
  'tier-high': 'tier-high',
  'tier-mid': 'tier-mid',
  'tier-low': 'tier-low',
};

/** Inverse of TIER_MODEL — resolves the tier a gateway response was served by. */
export const MODEL_TIER: Record<string, TierKey> = Object.entries(TIER_MODEL).reduce(
  (acc, [tier, model]) => {
    acc[model] = tier as TierKey;
    return acc;
  },
  {} as Record<string, TierKey>,
);
// Concrete Azure deployments mapped to tiers so resolveServedTier shows the
// real tier when the gateway echoes the underlying model name.
MODEL_TIER['gpt-5.6-sol'] = 'tier-high';
MODEL_TIER['gpt-5.6-terra'] = 'tier-mid';
MODEL_TIER['gpt-5.6-luna'] = 'tier-low';

export const TIER_LABEL: Record<TierKey, string> = {
  'tier-high': 'Tier High',
  'tier-mid': 'Tier Mid',
  'tier-low': 'Tier Low',
};

export interface TierPricing {
  inputCostPerToken: number;
  outputCostPerToken: number;
}

export const TIER_PRICING: Record<TierKey, TierPricing> = {
  'tier-high': { inputCostPerToken: 0.0000035, outputCostPerToken: 0.0000105 },
  'tier-mid': { inputCostPerToken: 0.0000005, outputCostPerToken: 0.0000015 },
  'tier-low': { inputCostPerToken: 0.0000001, outputCostPerToken: 0.0000004 },
};

export function isTierKey(value: unknown): value is TierKey {
  return value === 'tier-high' || value === 'tier-mid' || value === 'tier-low';
}

/** ~4 chars per token — a good rough estimate for English prompts. */
export function estimateTokens(text: string): number {
  return Math.max(1, Math.round(text.trim().length / 4));
}

/**
 * Resolve the tier a LiteLLM response was actually served by. Priority:
 *   1. the echoed `ae_routed_model` metadata (quality router records this),
 *   2. the response `model` field mapped through MODEL_TIER,
 *   3. the tier we requested (fallback).
 */
export function resolveServedTier(data: unknown, requestedTier: TierKey): TierKey {
  const payload = data as {
    model?: string;
    metadata?: { ae_routed_model?: string };
    _hidden_params?: { ae_routed_model?: string };
  };

  const routed =
    payload?.metadata?.ae_routed_model ?? payload?._hidden_params?.ae_routed_model;
  if (isTierKey(routed)) return routed;

  const model = payload?.model;
  if (model) {
    if (isTierKey(model)) return model;
    // model may carry a provider prefix e.g. "gemini/gemini-3.1-flash-lite".
    const bare = model.includes('/') ? model.split('/').pop()! : model;
    if (MODEL_TIER[bare]) return MODEL_TIER[bare];
  }

  return requestedTier;
}

/**
 * Best-effort cache-hit detection from a LiteLLM response. The exact shape
 * varies by version, so check the common signals; callers should treat a
 * `false` here as "miss/unknown" and never fabricate savings.
 */
export function resolveCacheHit(data: unknown): boolean {
  const payload = data as {
    _hidden_params?: { cache_hit?: boolean };
    cache_hit?: boolean;
  };
  return Boolean(payload?._hidden_params?.cache_hit ?? payload?.cache_hit);
}

export interface ParsedUsage {
  inputTokens: number;
  /** Visible text tokens only (excludes reasoning/thinking). */
  outputTokens: number;
  /** Reasoning tokens — billed but not shown. */
  thinkingTokens: number;
  /** Tokens used for cost (visible + thinking). */
  billedCompletion: number;
  costUsd: number;
}

/**
 * Parse usage + cost from a LiteLLM chat-completion response. Gemini thinking
 * models split reasoning from visible text in `completion_tokens_details`;
 * LiteLLM maps thoughtsTokenCount→reasoning_tokens, candidatesTokenCount→text_tokens.
 * Cost is billed on visible + thinking tokens.
 */
export function parseUsage(data: unknown, pricing: TierPricing): ParsedUsage {
  const payload = data as {
    usage?: {
      prompt_tokens?: number;
      completion_tokens?: number;
      completion_tokens_details?: { reasoning_tokens?: number; text_tokens?: number };
    };
  };
  const usage = payload?.usage;
  const inputTokens = usage?.prompt_tokens ?? 0;
  const billedCompletion = usage?.completion_tokens ?? 0;
  const details = usage?.completion_tokens_details;
  const thinkingTokens = details?.reasoning_tokens ?? 0;
  const outputTokens = details?.text_tokens ?? billedCompletion;
  const costUsd =
    inputTokens * pricing.inputCostPerToken + billedCompletion * pricing.outputCostPerToken;

  return {
    inputTokens,
    outputTokens,
    thinkingTokens,
    billedCompletion,
    costUsd: Math.max(0, costUsd),
  };
}

export interface DemoCompletion {
  response: string;
  inputTokens: number;
  outputTokens: number;
  thinkingTokens: number;
  costUsd: number;
  source: 'demo';
}

/**
 * Deterministic, prompt-aware simulated completion used when the live gateway
 * is unreachable. Token counts and cost derive from real tier pricing so the
 * side-by-side comparison stays believable offline.
 */
export function buildDemoCompletion(prompt: string, tier: TierKey): DemoCompletion {
  const words = prompt.trim().replace(/\s+/g, ' ').split(' ');
  const topic = words.slice(0, 10).join(' ') + (words.length > 10 ? '…' : '');
  const model = TIER_LABEL[tier] ?? tier;

  const response =
    `Here is a structured approach to "${topic}":\n\n` +
    `1. Clarify the objective and the hard constraints (budget, latency, and quality targets).\n` +
    `2. Decompose the task into smaller steps and map the dependencies between them.\n` +
    `3. Draft an initial solution, then validate it against each constraint in turn.\n` +
    `4. Tighten the weakest step and summarise the trade-offs you accepted.\n\n` +
    `(Offline demo mode — generated locally as ${model} because the live gateway did not respond. ` +
    `Reconnect the gateway to see a real model completion.)`;

  const inputTokens = estimateTokens(prompt);
  const outputTokens = estimateTokens(response);
  // tier-high "thinks" more; reflect that in (billed) reasoning tokens.
  const thinkingTokens =
    tier === 'tier-high'
      ? Math.round(outputTokens * 0.4)
      : tier === 'tier-mid'
        ? Math.round(outputTokens * 0.15)
        : 0;
  const billedCompletion = outputTokens + thinkingTokens;
  const pricing = TIER_PRICING[tier] ?? TIER_PRICING['tier-mid'];
  const costUsd =
    inputTokens * pricing.inputCostPerToken + billedCompletion * pricing.outputCostPerToken;

  return {
    response,
    inputTokens,
    outputTokens,
    thinkingTokens,
    costUsd: Math.max(0, costUsd),
    source: 'demo',
  };
}

/**
 * Real cost computed by LiteLLM, read from the `x-litellm-response-cost` header.
 * This is the authoritative cost (uses the actual served model's price map),
 * preferred over our metadata-derived estimate. Returns null if absent.
 */
export function readResponseCost(headers: Headers): number | null {
  const raw = headers.get('x-litellm-response-cost');
  if (raw == null) return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/**
 * Semantic-cache hit detection from headers. The redis-semantic cache only
 * reports `x-litellm-semantic-similarity` when it matched an entry; treat a
 * similarity at/above the configured 0.92 threshold as a hit.
 */
export function readCacheHit(headers: Headers): boolean {
  const sim = headers.get('x-litellm-semantic-similarity');
  if (sim == null) return false;
  const n = Number(sim);
  return Number.isFinite(n) && n >= 0.92;
}

export function gatewayConfig(): { url: string; masterKey: string } {
  return {
    url: process.env.LITELLM_URL ?? '',
    masterKey: process.env.LITELLM_MASTER_KEY ?? '',
  };
}
