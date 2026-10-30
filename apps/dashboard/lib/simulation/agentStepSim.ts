/**
 * Playground agent-step mock (Node.js routes only — not imported from Edge middleware).
 */
import { buildDemoCompletion, TIER_MODEL, type TierKey } from '@/lib/gateway'
import { WORKFLOW } from '@/lib/workflow'

export function simulateAgentStep(body: unknown): Record<string, unknown> {
  const o = typeof body === 'object' && body !== null ? (body as Record<string, unknown>) : {}
  const agentId = typeof o.agentId === 'string' ? o.agentId : 'intake'
  const prompt = typeof o.prompt === 'string' ? o.prompt : 'Simulated claim intake packet.'
  const mode = o.mode === 'optimized' ? 'optimized' : 'baseline'
  const spec = WORKFLOW.find((s) => s.id === agentId) ?? WORKFLOW[0]
  const tier: TierKey =
    mode === 'optimized' && spec.expectedTier !== 'tier-high' ? spec.expectedTier : 'tier-high'
  const demo = buildDemoCompletion(prompt, tier)
  const routedTo: TierKey =
    mode === 'optimized' && Boolean((o.optimize as Record<string, unknown>)?.routing)
      ? 'tier-mid'
      : tier

  return {
    id: spec.id,
    label: spec.label,
    role: spec.role,
    dependsOn: spec.dependsOn,
    tier: routedTo,
    model: TIER_MODEL[routedTo],
    inputTokens: demo.inputTokens,
    outputTokens: demo.outputTokens,
    thinkingTokens: demo.thinkingTokens,
    costUsd: demo.costUsd,
    latencyMs: 820 + demo.inputTokens,
    cacheState: mode === 'optimized' ? 'hit' : 'miss',
    routedFrom: tier,
    routedTo,
    promptTokensBefore: demo.inputTokens + 400,
    promptTokensAfter: demo.inputTokens,
    compressionSource: mode === 'optimized' ? 'local' : null,
    systemPromptOriginal: spec.systemPrompt.slice(0, 200),
    systemPromptSent: spec.systemPrompt.slice(0, 120),
    userMessage: prompt,
    output: demo.response,
    source: 'demo',
  }
}
