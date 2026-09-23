/**
 * Rolls per-agent run results into the comparison aggregate.
 */
import { type RunAggregate, type SubAgentResult, type SubAgentSpec, type WorkflowMode } from '@/lib/workflow';

export function buildAggregate(
  mode: WorkflowMode,
  resultsById: Record<string, SubAgentResult>,
  specs: SubAgentSpec[],
): RunAggregate {
  const subagents = specs.map((s) => resultsById[s.id]).filter(Boolean) as SubAgentResult[];
  return {
    mode,
    subagents,
    totalCostUsd: subagents.reduce((s, a) => s + a.costUsd, 0),
    totalInputTokens: subagents.reduce((s, a) => s + a.inputTokens, 0),
    totalOutputTokens: subagents.reduce((s, a) => s + a.outputTokens, 0),
    totalThinkingTokens: subagents.reduce((s, a) => s + a.thinkingTokens, 0),
    totalLatencyMs: subagents.reduce((s, a) => s + a.latencyMs, 0),
    cacheHits: subagents.filter((a) => a.cacheState === 'hit').length,
    downgradedCount: subagents.filter((a) => a.routedTo !== 'tier-high').length,
  };
}

// ---------------------------------------------------------------------------
// Small UI components
// ---------------------------------------------------------------------------
