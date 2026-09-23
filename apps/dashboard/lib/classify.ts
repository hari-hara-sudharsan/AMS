/**
 * Server-side prompt complexity classifier used by the workflow orchestrator to
 * make an OBSERVABLE routing decision per subagent.
 *
 * The deployed gateway runs complexity routing via `route_mode=quality`, but it
 * does not expose which tier it picked (the response `model` stays `tier-auto`
 * and `x-litellm-model-id` is an opaque hash). To show the client exactly which
 * tier each subagent landed on — and to bill the real cost at that tier — we run
 * the same classifier (a cheap Azure model via the `tier-low` alias, identical
 * thresholds) here, then pin the call to the chosen tier alias. Same routing
 * logic, fully observable.
 *
 * Mirrors the thresholds in `services/gateway/routers/route_quality_gate.py` and
 * `app/api/gateway/classify/route.ts`.
 */

import type { TierKey } from './gateway';

const CLASSIFIER_MODEL = 'tier-low';
const CLASSIFIER_PROMPT_MAX_CHARS = 600;
const CLASSIFY_TIMEOUT_MS = 15_000;

const SYSTEM_PROMPT = `You are a prompt complexity classifier. Rate the user's prompt complexity from 0.0 to 1.0.
- 0.0–0.32: trivial (classify, label, lookup, simple extract)
- 0.33–0.65: moderate (summarise, compare, short explain, structured output)
- 0.66–1.0: complex (multi-step reasoning, synthesis, code generation, design, proof)
Respond with valid JSON only, no markdown: {"complexity": <float between 0.0 and 1.0>}`;

export function tierForScore(score: number): TierKey {
  if (score >= 0.66) return 'tier-high';
  if (score >= 0.33) return 'tier-mid';
  return 'tier-low';
}

const COMPLEX_SIGNALS = [
  'plan', 'design', 'architect', 'prove', 'optimi', 'synthesi', 'code', 'implement',
  'debug', 'analyz', 'compare', 'tradeoff', 'strategy', 'multi-step', 'reason',
  'explain why', 'derive', 'evaluate', 'refactor', 'forecast', 'weigh', 'rank', 'justif',
];
const TRIVIAL_SIGNALS = [
  'classify', 'label', 'lookup', 'list', 'define', 'translate', 'what is',
  'yes or no', 'extract', 'format', 'count', 'spell', 'capital of', 'summar', 'rewrite',
];

/** Network-free heuristic complexity estimate (offline / fallback). */
export function heuristicComplexity(text: string): number {
  const t = text.toLowerCase();
  const wordCount = t.split(/\s+/).filter(Boolean).length;
  let score = Math.min(0.6, wordCount / 100);
  for (const s of COMPLEX_SIGNALS) if (t.includes(s)) score += 0.14;
  for (const s of TRIVIAL_SIGNALS) if (t.includes(s)) score -= 0.14;
  const clauses = (t.match(/[.,;?]/g) || []).length;
  score += Math.min(0.2, clauses * 0.02);
  return Math.max(0.05, Math.min(0.98, score));
}

export interface ClassifyResult {
  complexity: number;
  tier: TierKey;
  source: 'gateway' | 'heuristic';
}

/**
 * Classify a prompt's complexity. Calls the gateway flash-lite classifier;
 * falls back to the local heuristic on timeout/error. When `demo` is true the
 * gateway call is skipped entirely.
 */
export async function classifyTier(
  text: string,
  opts: { gatewayUrl: string; masterKey: string; demo?: boolean; tags?: string[] },
): Promise<ClassifyResult> {
  if (opts.demo) {
    const complexity = heuristicComplexity(text);
    return { complexity, tier: tierForScore(complexity), source: 'heuristic' };
  }

  const truncated = text.slice(0, CLASSIFIER_PROMPT_MAX_CHARS);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), CLASSIFY_TIMEOUT_MS);
  try {
    const resp = await fetch(`${opts.gatewayUrl}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${opts.masterKey}`,
      },
      body: JSON.stringify({
        model: CLASSIFIER_MODEL,
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: truncated },
        ],
        // no temperature -- the tier-low Azure deployment (gpt-5.6-luna) is a
        // reasoning-style model that rejects any non-default temperature.
        max_tokens: 64,
        metadata: {
          source: 'playground-workflow-classify',
          // Attribute the billed classifier call to the playground project.
          // Langfuse/economics expect a LIST of "key:value" strings; tags_dict
          // mirrors the SDK contract for the dict-consuming gateway hook path.
          ...(opts.tags
            ? {
                tags: opts.tags,
                tags_dict: Object.fromEntries(
                  opts.tags.map((t) => t.split(':', 2) as [string, string]),
                ),
              }
            : {}),
        },
      }),
      signal: controller.signal,
    });
    if (!resp.ok) throw new Error(`gateway ${resp.status}`);
    const payload = await resp.json();
    const content: string = payload.choices?.[0]?.message?.content?.trim() ?? '';
    const jsonStr = content.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '').trim();
    const parsed = JSON.parse(jsonStr);
    const complexity = Math.max(0, Math.min(1, Number(parsed.complexity ?? 0.5)));
    return { complexity, tier: tierForScore(complexity), source: 'gateway' };
  } catch (err) {
    console.warn('classifyTier: heuristic fallback —', err instanceof Error ? err.message : err);
    const complexity = heuristicComplexity(text);
    return { complexity, tier: tierForScore(complexity), source: 'heuristic' };
  } finally {
    clearTimeout(timer);
  }
}
