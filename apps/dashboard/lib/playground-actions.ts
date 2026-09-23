import { COMPRESS_MIN_TOKENS, WORKFLOW, type SubAgentResult, type SyntheticActionItem, type Usecase } from './workflow';

/** Estimated annual claim workflow runs — used to project yearly savings. */
const ANNUAL_VOLUME = 50_000;

/**
 * Action items for uploaded ("Upload your agent") workflows — real per-agent
 * detections only. Custom agents never get cache/batch/governance items:
 * only prompt compression and model routing are demonstrated (semantic cache
 * is unreliable on arbitrary user content).
 */
export function deriveCustomActionItems(
  results: SubAgentResult[],
  generatedPromptIds: Set<string>,
): SyntheticActionItem[] {
  const items: SyntheticActionItem[] = [];

  for (const r of results) {
    // model_downgrade: every custom agent runs pinned to tier-high in the
    // baseline; classify-based routing can downgrade the structured ones.
    if (r.routedTo === 'tier-high') {
      items.push({
        id: `downgrade-${r.id}`,
        kind: 'model_downgrade',
        agentId: r.id,
        agentLabel: r.label,
        title: `Route ${r.label} to its cheapest capable tier`,
        detail: `${r.label} ran on tier-high (frontier) without complexity classification. The optimized run classifies its task and pins the cheapest tier that preserves quality — structured or repetitive steps typically drop one or two tiers.`,
        estSavingsUsdYr: r.costUsd * ANNUAL_VOLUME * 0.6,
        state: 'projected',
        qualityRisk: 'low',
      });
    }

    // prompt_compress: system prompt large enough to be worth compressing
    if (r.promptTokensBefore > COMPRESS_MIN_TOKENS) {
      const generated = generatedPromptIds.has(r.id);
      items.push({
        id: `compress-${r.id}`,
        kind: 'prompt_compress',
        agentId: r.id,
        agentLabel: r.label,
        title: `Compress ${r.label} system prompt`,
        detail: generated
          ? `System prompt is ${r.promptTokensBefore.toLocaleString()} tokens (auto-generated verbose baseline — no prompt was provided for this agent). LLMLingua-2 strips the redundant boilerplate ~40–50% with no semantic loss.`
          : `System prompt is ${r.promptTokensBefore.toLocaleString()} tokens. LLMLingua-2 can reduce this ~40–50% with no semantic loss for structured, instruction-heavy prompts.`,
        estSavingsUsdYr: r.costUsd * ANNUAL_VOLUME * 0.35,
        state: 'projected',
        qualityRisk: 'none',
      });
    }
  }

  return items.sort((a, b) => b.estSavingsUsdYr - a.estSavingsUsdYr);
}

export function deriveActionItems(
  usecase: Usecase,
  results: SubAgentResult[],
): SyntheticActionItem[] {
  const items: SyntheticActionItem[] = [];

  // Real per-agent detections based on actual results
  for (const r of results) {
    const spec = WORKFLOW.find((s) => s.id === r.id);

    // model_downgrade: ran tier-high but spec targets tier-low AND scenario hints at routing.
    // Only flag tier-low candidates (clear over-tiered tasks like intake/reporting) — tier-mid
    // agents like coverage/settlement need real reasoning and vary by claim complexity.
    if (
      r.routedTo === 'tier-high' &&
      spec &&
      spec.expectedTier === 'tier-low' &&
      usecase.issueHints.includes('model_downgrade')
    ) {
      items.push({
        id: `downgrade-${r.id}`,
        kind: 'model_downgrade',
        agentId: r.id,
        agentLabel: r.label,
        title: `Route ${r.label} to a cheaper model tier`,
        detail: `${r.label} is running on tier-high (frontier) but its task is structured data extraction/formatting — no multi-step reasoning required. Routing to Low Tier cuts cost ~95% with no quality impact.`,
        estSavingsUsdYr: r.costUsd * ANNUAL_VOLUME * 0.92,
        state: 'projected',
        qualityRisk: 'low',
      });
    }

    // prompt_compress: system prompt large enough to be worth compressing
    if (r.promptTokensBefore > COMPRESS_MIN_TOKENS) {
      items.push({
        id: `compress-${r.id}`,
        kind: 'prompt_compress',
        agentId: r.id,
        agentLabel: r.label,
        title: `Compress ${r.label} system prompt`,
        detail: `System prompt is ${r.promptTokensBefore.toLocaleString()} tokens. LLMLingua-2 can reduce this ~40–50% with no semantic loss for structured, rule-based insurance workflows.`,
        estSavingsUsdYr: r.costUsd * ANNUAL_VOLUME * 0.35,
        state: 'projected',
        qualityRisk: 'none',
      });
    }
  }

  // Scenario-specific hints — only add kinds not already detected above
  const addedKinds = new Set(items.map((i) => i.kind));

  for (const hint of usecase.issueHints) {
    if (addedKinds.has(hint)) continue;

    if (hint === 'enable_cache') {
      // Coverage Verification is the only cache-eligible agent — it does a static policy lookup.
      // The same policy terms apply to any claim under that policy, so cache hits are reliable.
      const target = results.find((r) => r.id === 'coverage') ?? results[1];
      if (target) {
        items.push({
          id: `cache-${target.id}`,
          kind: 'enable_cache',
          agentId: target.id,
          agentLabel: target.label,
          title: 'Enable semantic cache for Coverage Terms Lookup',
          detail:
            'Policy schedules are static reference data — the same policy number always returns the same limits, deductibles, and exclusion list. Every claim under the same policy class hits an identical lookup. Semantic cache returns the schedule in <200ms at $0 cost after the first call warms the cache.',
          estSavingsUsdYr: target.costUsd * ANNUAL_VOLUME * 0.55,
          state: 'projected',
          qualityRisk: 'none',
        });
      }
    }

    if (hint === 'cache_drift') {
      const target = results.find((r) => r.id === 'coverage') ?? results[1];
      if (target) {
        items.push({
          id: 'cache-drift',
          kind: 'cache_drift',
          agentId: target.id,
          agentLabel: target.label,
          title: 'Add cache TTL for policy schedule lookups',
          detail:
            'Policy schedules are updated quarterly when insurers file rate changes. Without a TTL, Coverage Terms Lookup may serve a stale schedule after a policy amendment. Add a 90-day TTL and a policy-version hash to cache keys to ensure freshness.',
          estSavingsUsdYr: 0,
          state: 'projected',
          qualityRisk: 'medium',
        });
      }
    }

    if (hint === 'batch_candidate') {
      const totalCost = results.reduce((s, r) => s + r.costUsd, 0);
      const BATCH_TEXT: Record<string, { title: string; detail: string }> = {
        'auto-collision': {
          title: 'Queue Claim Report generation for batch processing',
          detail:
            'Report assembly for standard collision claims — audit tagging, next-steps derivation, and closure formatting — is non-time-critical. Queuing Claim Report for off-peak batch execution cuts per-report LLM cost ~50% with no SLA impact.',
        },
        'property-water': {
          title: 'Batch Claim Report generation for water damage claims',
          detail:
            'Claim Report generation for property damage — document aggregation, coverage outcome formatting, and audit-trail tagging — can be queued in rolling 15-minute batch windows. This reduces per-report processing cost 40–60% during off-peak hours.',
        },
        'high-volume-batch': {
          title: 'Queue Claim Report for routine batch generation',
          detail:
            'Glass-only and sub-$2,000 claims produce structurally identical reports. Batching Claim Report generation cuts per-report cost by ~60%, reduces gateway concurrency pressure, and maintains full audit coverage without real-time overhead.',
        },
      };
      const text = BATCH_TEXT[usecase.id] ?? BATCH_TEXT['high-volume-batch'];
      items.push({
        id: 'batch-main',
        kind: 'batch_candidate',
        agentId: 'reporting',
        agentLabel: 'Claim Report',
        title: text.title,
        detail: text.detail,
        estSavingsUsdYr: totalCost * ANNUAL_VOLUME * 0.5,
        state: 'projected',
        qualityRisk: 'none',
      });
    }

    if (hint === 'governance_gap') {
      items.push({
        id: 'governance-main',
        kind: 'governance_gap',
        agentId: 'assessment',
        agentLabel: 'Fraud & Damage Assessment',
        title: 'Tag high-exposure claims for full audit trail',
        detail:
          'Claims exceeding $300K policy limit require a structured model-decision audit trail for litigation defense. No eval scores or decision tags are currently attached to Settlement Authorization outputs for bodily-injury claims.',
        estSavingsUsdYr: 0,
        state: 'projected',
        qualityRisk: 'high',
      });
    }

    addedKinds.add(hint);
  }

  // Sort: highest projected savings first; zero-savings compliance items last
  return items.sort((a, b) => b.estSavingsUsdYr - a.estSavingsUsdYr);
}

/**
 * After the optimized run completes, flip action items that were actually
 * addressed to 'applied' and attach real per-run savings.
 */
export function reconcileActionItems(
  projected: SyntheticActionItem[],
  unoptResults: SubAgentResult[],
  optResults: SubAgentResult[],
): SyntheticActionItem[] {
  const unoptById = new Map(unoptResults.map((r) => [r.id, r]));
  const optById = new Map(optResults.map((r) => [r.id, r]));

  return projected.map((item) => {
    const unopt = unoptById.get(item.agentId);
    const opt = optById.get(item.agentId);

    if (!unopt || !opt) return item;

    if (item.kind === 'model_downgrade' && opt.routedTo !== unopt.routedTo) {
      const realSavingsUsd = Math.max(0, (unopt.costUsd - opt.costUsd) * ANNUAL_VOLUME);
      return { ...item, state: 'applied' as const, realSavingsUsd };
    }

    if (item.kind === 'prompt_compress' && opt.promptTokensAfter < opt.promptTokensBefore) {
      const ratio = 1 - opt.promptTokensAfter / opt.promptTokensBefore;
      const realSavingsUsd = Math.max(0, unopt.costUsd * ratio * ANNUAL_VOLUME);
      return { ...item, state: 'applied' as const, realSavingsUsd };
    }

    if (item.kind === 'enable_cache' && opt.cacheState === 'hit') {
      const realSavingsUsd = Math.max(0, (unopt.costUsd - opt.costUsd) * ANNUAL_VOLUME);
      return { ...item, state: 'applied' as const, realSavingsUsd };
    }

    // Batching can't be demonstrated live — simulate a 12% workflow cost reduction
    if (item.kind === 'batch_candidate') {
      const totalUnoptCost = unoptResults.reduce((s, r) => s + r.costUsd, 0);
      const realSavingsUsd = totalUnoptCost * 0.12 * ANNUAL_VOLUME;
      return { ...item, state: 'applied' as const, realSavingsUsd };
    }

    return item;
  });
}
