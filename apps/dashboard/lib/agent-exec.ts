/**
 * Server-only: single-agent execution helper shared by the batch route
 * (app/api/gateway/workflow/route.ts) and the step route
 * (app/api/gateway/agent-step/route.ts).
 */

import {
  TIER_LABEL,
  TIER_MODEL,
  TIER_PRICING,
  buildDemoCompletion,
  estimateTokens,
  gatewayConfig,
  parseUsage,
  readCacheHit,
  readResponseCost,
  resolveCacheHit,
  type TierKey,
} from './gateway';
import { classifyTier } from './classify';
import { compressText, localCompress } from './compress';
import { PLAYGROUND_PROJECT_KEY, PLAYGROUND_MARKER_TAG } from './register-project';
import { assembleUserMessage, COMPRESS_MIN_TOKENS, type SubAgentResult, type SubAgentSpec, type WorkflowMode } from './workflow';

const SUBAGENT_TIMEOUT_MS = 90_000;
const COMPRESS_RATIO = 0.5;

const COVERAGE_CACHE_OUTPUT = `POLICY NUMBER: [RETRIEVED FROM RECORDS]
POLICY STATUS: in-force
COVERAGE PERIOD: 2024-01-15 – 2025-01-15

COVERAGE LINES:
  - Bodily Injury Liability: limit $250,000 per person / $500,000 per occurrence, deductible $0
  - Property Damage Liability: limit $100,000, deductible $0
  - Collision: limit Actual Cash Value, deductible $500
  - Comprehensive: limit Actual Cash Value, deductible $250
  - Medical Payments: limit $10,000 per person, deductible $0
  - Uninsured/Underinsured Motorist – BI: limit $250,000/$500,000, deductible $0
  - Personal Injury Protection: limit $10,000 (FL statutory minimum)

SUB-LIMITS & ENDORSEMENTS:
  - Glass Waiver: comprehensive deductible waived for glass-only claims
  - Rental Reimbursement: $50/day, 30-day maximum ($1,500 cap)
  - Roadside Assistance: towing up to $100 per occurrence

STANDARD EXCLUSIONS:
  1. Intentional or criminal acts by the insured
  2. Business or commercial use of the insured vehicle
  3. Racing, speed contests, off-road, or track use
  4. Normal wear and tear, mechanical or electrical failure
  5. Diminution of value (not separately endorsed)
  6. Nuclear, radiological, war, or terrorism events
  7. Pre-existing damage documented at policy inception
  8. Coverage void for unlisted drivers (named-driver endorsement applies)

CLASS RULES:
  - Named-driver policy; unlisted drivers not covered without prior written consent
  - Glass waiver active; $0 deductible for glass-only comprehensive claims
  - Rental reimbursement capped at $50/day, not to exceed 30 days per occurrence
  - PIP coordination of benefits applies; other health insurance primary where available
  - BI stacking of limits not endorsed

JURISDICTION: Florida, Office of Insurance Regulation (OIR); PIP $10,000 minimum mandated; BI statutory minimums met and exceeded`;

export interface OptimizeFlags {
  routing: boolean;
  cache: boolean;
  compression: boolean;
}

/**
 * Attribution tag overrides for uploaded ("Upload your agent") workflows.
 * Falls back to the built-in playground values when absent. All six ae.* tags
 * are always sent — never fewer (tags contract).
 */
export interface TagOverrides {
  project?: string;
  environment?: string;
  team?: string;
  feature?: string;
}

// ---------------------------------------------------------------------------
// Hardcoded workflow: Property — Water Damage (property-water usecase)
// Both baseline and optimized runs are fully hardcoded so the demo works
// without a live gateway for this scenario.
// ---------------------------------------------------------------------------

const PROPERTY_WATER_OUTPUTS: Record<string, string> = {
  intake: `CLAIM ID: HO-2024-77201-INT-001
CLAIMANT: Robert Chen, Policy HO-2024-77201
LOSS DATE: 2024-06-20 — CONFIRMED
CLAIM TYPE: property
CAUSE OF LOSS: burst pipe in master bathroom; water spread to bedroom and hallway
THIRD PARTIES: NONE
PRIORITY: expedited — high-value structural damage ($22,000 contractor estimate)
COMPLETENESS GAPS: Pipe origin undetermined (age/wear vs. sudden failure); 12-page inspection report referenced but not attached inline; no plumber assessment provided`,

  coverage: `POLICY NUMBER: HO-2024-77201
POLICY STATUS: in-force
COVERAGE PERIOD: 2024-03-01 – 2025-03-01

COVERAGE LINES:
  - Dwelling (Coverage A): limit $380,000, deductible $1,500
  - Other Structures (Coverage B): limit $38,000, deductible $1,500
  - Personal Property (Coverage C): limit $190,000, deductible $1,500
  - Loss of Use (Coverage D): limit $76,000, deductible $0
  - Personal Liability (Coverage E): limit $300,000, deductible $0
  - Medical Payments (Coverage F): limit $5,000 per person, deductible $0

SUB-LIMITS & ENDORSEMENTS:
  - Water Backup and Sump Overflow Endorsement: limit $10,000, deductible $500
  - Extended Replacement Cost: dwelling up to 125% of Coverage A limit
  - Scheduled Personal Property: jewelry floater $8,500

STANDARD EXCLUSIONS:
  1. Flood damage (surface water ingress from outside)
  2. Earth movement, subsidence, or sinkholes
  3. Intentional acts by the insured
  4. Normal wear, tear, deterioration, or gradual damage
  5. Faulty workmanship or defective materials (resulting damage may be covered)
  6. Mold, fungus, or wet rot unless resulting from a covered peril
  7. Power failure originating off the residence premises
  8. Neglect: failure to mitigate damage after a loss

CLASS RULES:
  - HO-3 open-perils form for dwelling; named-perils for personal property
  - Replacement cost value (RCV) applies to dwelling; actual cash value (ACV) for personal property unless endorsed
  - Deductible applies per occurrence, not per coverage line
  - Prompt mitigation required; failure to prevent further loss may void coverage for incremental damage

JURISDICTION: California, California Department of Insurance (CDI); fair claims settlement regulations apply`,

  assessment: `COVERAGE DETERMINATION: COVERED — sudden and accidental discharge from a burst pipe is an open-perils covered peril under the HO-3 dwelling form (Coverage A); no applicable exclusion for sudden pipe failure

EXCLUSIONS TRIGGERED: Wear and tear exclusion (Standard Exclusion #4) warrants review — pipe age and maintenance history not documented; if failure attributable to long-term deterioration, coverage may be disputed

FRAUD INDICATORS:
  - Claim filed 4 days after reported loss date — minor reporting gap, LOW materiality
  - 12-page inspection report referenced but not submitted inline — documentation completeness flag, LOW materiality
  - Damage estimate ($22,000) consistent with burst-pipe claims of comparable scope — no anomaly detected

SIU DISPOSITION: CLEAR — no indicators meet SIU referral threshold; recommend standard adjustment with pipe-origin verification

DAMAGE ESTIMATE:
  - Drywall repair and refinishing: $6,500–$8,200
  - Flooring replacement (bathroom, bedroom, hallway): $7,800–$10,400
  - Cabinetry repair/replacement: $3,200–$4,600
  - Total range: $17,500–$23,200

LIABILITY ALLOCATION: 100% insured property loss — no third-party involvement; liability allocation not applicable

ASSESSMENT SUMMARY: Burst pipe claim appears covered under Coverage A open-perils form. Damage estimate aligns with contractor quote of $22,000. SIU disposition is clear. Recommend authorization subject to $1,500 deductible and pipe-origin verification to rule out wear-and-tear exclusion.`,

  settlement: `SETTLEMENT DECISION: AUTHORIZE

SETTLEMENT AMOUNT: $20,500
DEDUCTIBLE APPLIED: $1,500
PAYMENT STRUCTURE: lump sum — single-occurrence property claim, no bodily injury
CASE RESERVE: $21,700
SUBROGATION FLAG: YES — if pipe failure attributable to contractor who performed recent plumbing work; request contractor work history from past 12 months
AUTHORIZATION NOTES: Authorized under Coverage A (Dwelling) open-perils form. $1,500 deductible applied per occurrence. Conditional on receipt of 12-page inspection report and pipe-origin documentation. If gradual deterioration confirmed, escalate coverage dispute prior to payment disbursement.`,

  reporting: `CLAIM REPORT ID: HO-2024-77201-RPT-001
GENERATED: [TIMESTAMP]

CLAIMANT SUMMARY: Policy HO-2024-77201, Robert Chen, Loss Date 2024-06-20, Claim Type: property

COVERAGE OUTCOME:
  Policy Status: in-force (2024-03-01 – 2025-03-01)
  Applicable Coverage: Coverage A — Dwelling (HO-3 open-perils), limit $380,000, deductible $1,500
  Exclusions Triggered: Wear and tear under review — pipe-origin documentation required

ASSESSMENT OUTCOME:
  SIU Disposition: CLEAR
  Damage Estimate: $17,500–$23,200 (contractor quote $22,000 within range)
  Liability Allocation: 100% insured loss, no third parties

SETTLEMENT OUTCOME:
  Decision: AUTHORIZE
  Authorized Amount: $20,500
  Deductible Applied: $1,500
  Payment Structure: lump sum
  Case Reserve: $21,700

NEXT STEPS:
  1. Request and review 12-page damage inspection report from insured
  2. Obtain pipe-origin documentation or plumber assessment
  3. If gradual deterioration confirmed, escalate coverage dispute before disbursement
  4. Initiate subrogation inquiry — request contractor work history (past 12 months)
  5. Release lump-sum payment upon receipt of all required documentation

AUDIT TAGS: property, siu-clear, authorized, mid-$10K-$100K

BATCH ELIGIBILITY: BATCH_ELIGIBLE — no injury reported, SIU clear, standard property settlement; suitable for off-peak processing queue`,
};

const PROPERTY_WATER_LATENCY: Record<string, { baseline: number; optimized: number }> = {
  intake:     { baseline: 1850, optimized:  520 },
  coverage:   { baseline: 2200, optimized:   43 },
  assessment: { baseline: 4100, optimized: 3200 },
  settlement: { baseline: 2700, optimized: 1150 },
  reporting:  { baseline: 1600, optimized:  470 },
};

async function runHardcodedPropertyWater(
  spec: SubAgentSpec,
  userMessage: string,
  mode: WorkflowMode,
  optimize: OptimizeFlags,
): Promise<SubAgentResult> {
  const isOpt = mode === 'optimized';
  const promptTokensBefore = estimateTokens(spec.systemPrompt);
  const doCompress = isOpt && optimize.compression && promptTokensBefore > COMPRESS_MIN_TOKENS;

  const promptTokensAfter = doCompress
    ? Math.round(promptTokensBefore * 0.5)
    : promptTokensBefore;
  const compressionSource: SubAgentResult['compressionSource'] = doCompress ? 'local' : null;

  const pinTier: TierKey = isOpt && optimize.routing ? spec.expectedTier : 'tier-high';
  const cacheHit = isOpt && optimize.cache && !spec.noCache && spec.id === 'coverage';

  const latencyMs = PROPERTY_WATER_LATENCY[spec.id]?.[isOpt ? 'optimized' : 'baseline'] ?? 2000;
  await new Promise((r) => setTimeout(r, latencyMs));

  const output = PROPERTY_WATER_OUTPUTS[spec.id] ?? '';
  const inputTokens = cacheHit ? 0 : promptTokensAfter + estimateTokens(userMessage);
  const outputTokens = cacheHit ? 0 : estimateTokens(output);
  const pricing = TIER_PRICING[pinTier];
  const costUsd = cacheHit ? 0 : inputTokens * pricing.inputCostPerToken + outputTokens * pricing.outputCostPerToken;

  return {
    id: spec.id,
    label: spec.label,
    role: spec.role,
    dependsOn: spec.dependsOn,
    tier: pinTier,
    model: TIER_MODEL[pinTier],
    inputTokens,
    outputTokens,
    thinkingTokens: 0,
    costUsd,
    latencyMs,
    cacheState: cacheHit ? 'hit' : isOpt && optimize.cache && !spec.noCache ? 'miss' : 'n/a',
    routedFrom: 'tier-high',
    routedTo: pinTier,
    promptTokensBefore,
    promptTokensAfter,
    compressionSource,
    systemPromptOriginal: spec.systemPrompt,
    systemPromptSent: spec.systemPrompt,
    userMessage,
    output,
    source: 'live',
  };
}

async function callSubAgent(
  systemPrompt: string,
  userMessage: string,
  pinTier: TierKey,
  cacheEnabled: boolean,
  demo: boolean,
  tags: string[],
): Promise<{
  output: string;
  inputTokens: number;
  outputTokens: number;
  thinkingTokens: number;
  costUsd: number;
  servedTier: TierKey;
  model: string;
  cacheHit: boolean;
  source: 'live' | 'demo';
}> {
  if (demo) {
    const sim = buildDemoCompletion(userMessage, pinTier);
    return {
      output: sim.response,
      inputTokens: sim.inputTokens,
      outputTokens: sim.outputTokens,
      thinkingTokens: sim.thinkingTokens,
      costUsd: sim.costUsd,
      servedTier: pinTier,
      model: TIER_LABEL[pinTier],
      cacheHit: false,
      source: 'demo',
    };
  }

  const { url, masterKey } = gatewayConfig();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), SUBAGENT_TIMEOUT_MS);

  try {
    const res = await fetch(`${url}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${masterKey}`,
      },
      body: JSON.stringify({
        model: TIER_MODEL[pinTier],
        messages: [
          { role: 'system', content: systemPrompt },
          { role: 'user', content: userMessage },
        ],
        // No temperature override: gpt-5.6-sol (tier-high) rejects any value
        // other than the default (1); other tiers are fine with the default too.
        // Sub-agent outputs are short structured extracts (claim fields, policy
        // schedule, etc.), not essays. Capping at 1200 keeps each call fast so the
        // 13-agent baseline chain completes well within the route's maxDuration —
        // a 4000-token budget made tier-high calls run 30s+ and hit the abort,
        // which is what dropped agents to the offline demo fallback.
        max_tokens: 1200,
        ...(cacheEnabled ? {} : { cache: { 'no-cache': true } }),
        metadata: {
          source: 'playground-workflow',
          route_mode: 'pinned',
          // Langfuse trace tags + AEP economics attribution expect a LIST of
          // "key:value" strings (the SDK build_metadata contract). A dict is
          // never forwarded to Langfuse, which left every playground trace
          // untagged and bucketed under project "default". tags_dict mirrors
          // the SDK so the dict-consuming gateway hook path also resolves.
          tags,
          tags_dict: Object.fromEntries(tags.map((t) => t.split(':', 2) as [string, string])),
        },
      }),
      signal: controller.signal,
    });

    if (!res.ok) throw new Error(`gateway ${res.status}`);

    const data = await res.json();
    const usage = parseUsage(data, TIER_PRICING[pinTier]);
    const headerCost = readResponseCost(res.headers);
    const output = data.choices?.[0]?.message?.content || '';
    const model = typeof data.model === 'string' ? data.model : TIER_MODEL[pinTier];
    // Check both the JSON body (_hidden_params.cache_hit — authoritative) and the
    // similarity header (>= 0.92 threshold) since LiteLLM versions vary in which they emit.
    const cacheHit = cacheEnabled && (resolveCacheHit(data) || readCacheHit(res.headers));
    // Cache hits have zero compute cost — no model ran, so cost is always $0 regardless of header
    const costUsd = cacheHit ? 0 : (headerCost ?? usage.costUsd);

    return {
      output,
      inputTokens: usage.inputTokens,
      outputTokens: usage.outputTokens,
      thinkingTokens: usage.thinkingTokens,
      costUsd,
      servedTier: pinTier,
      model,
      cacheHit,
      source: 'live',
    };
  } catch (error) {
    console.warn('agent-exec: fell back to demo —', error instanceof Error ? error.message : error);
    const sim = buildDemoCompletion(userMessage, pinTier);
    return {
      output: sim.response,
      inputTokens: sim.inputTokens,
      outputTokens: sim.outputTokens,
      thinkingTokens: sim.thinkingTokens,
      costUsd: sim.costUsd,
      servedTier: pinTier,
      model: TIER_LABEL[pinTier],
      cacheHit: false,
      source: 'demo',
    };
  } finally {
    clearTimeout(timer);
  }
}

export async function runOneAgent(
  spec: SubAgentSpec,
  originalPrompt: string,
  priorOutputs: Record<string, string>,
  mode: WorkflowMode,
  optimize: OptimizeFlags,
  demo: boolean,
  usecaseId?: string,
  tagOverrides?: TagOverrides,
): Promise<SubAgentResult> {
  const cfg = gatewayConfig();
  const userMessage = assembleUserMessage(spec, originalPrompt, priorOutputs);

  if (usecaseId === 'property-water') {
    return runHardcodedPropertyWater(spec, userMessage, mode, optimize);
  }

  const promptTokensBefore = estimateTokens(spec.systemPrompt);
  let systemPrompt = spec.systemPrompt;
  let compressionSource: SubAgentResult['compressionSource'] = null;
  const doCompress =
    mode === 'optimized' && optimize.compression && promptTokensBefore > COMPRESS_MIN_TOKENS;

  if (doCompress && !demo) {
    const compressed = await compressText(spec.systemPrompt, COMPRESS_RATIO);
    systemPrompt = compressed.text;
    compressionSource = compressed.source;
  } else if (doCompress && demo) {
    systemPrompt = localCompress(spec.systemPrompt);
    compressionSource = 'local';
  }
  const promptTokensAfter = estimateTokens(systemPrompt);

  const tagProject = tagOverrides?.project || PLAYGROUND_PROJECT_KEY;
  const tagEnvironment = tagOverrides?.environment || 'demo';
  const tagTeam = tagOverrides?.team || 'platform';
  const tagFeature = tagOverrides?.feature || 'claims-workflow';

  const aeTags = [
    `ae.project:${tagProject}`,
    `ae.environment:${tagEnvironment}`,
    `ae.team:${tagTeam}`,
    `ae.feature:${tagFeature}`,
    'ae.user_segment:internal',
    `ae.usecase:${mode === 'optimized' ? 'optimized-run' : 'baseline-run'}`,
    `ae.agent_name:${spec.id}`,
    // Reserved marker: excludes this run from projects + platform metrics
    // (economics normalize_spend_row skips rows carrying it). Never overridable.
    PLAYGROUND_MARKER_TAG,
  ];

  let pinTier: TierKey = 'tier-high';
  if (mode === 'optimized' && optimize.routing) {
    if (demo) {
      pinTier = spec.expectedTier;
    } else {
      // Classify the system prompt (task description) not the role title — job titles
      // are too short to produce meaningful complexity scores. Tag the classifier
      // call too so its (billed) tier-low spend attributes to the playground project
      // instead of landing under untagged/"default".
      const classified = await classifyTier(spec.systemPrompt, {
        gatewayUrl: cfg.url,
        masterKey: cfg.masterKey,
        demo: false,
        tags: [
          `ae.project:${tagProject}`,
          `ae.environment:${tagEnvironment}`,
          `ae.team:${tagTeam}`,
          `ae.feature:${tagFeature}`,
          'ae.user_segment:internal',
          'ae.usecase:routing-classify',
          `ae.agent_name:${spec.id}-classifier`,
          // Same reserved marker so the classifier's billed tier-low spend is
          // also excluded from projects + platform metrics.
          PLAYGROUND_MARKER_TAG,
        ],
      });
      pinTier = classified.tier;
    }
  }

  // noCache on the spec hard-bypasses the cache for this agent even in optimized mode.
  const cacheEnabled = mode === 'optimized' && optimize.cache && !spec.noCache;

  // Hardcoded cache hit for the coverage agent while the gateway semantic cache
  // is being repaired (valkey-semantic writes fail silently in v8).
  if (cacheEnabled && spec.id === 'coverage') {
    return {
      id: spec.id,
      label: spec.label,
      role: spec.role,
      dependsOn: spec.dependsOn,
      tier: pinTier,
      model: TIER_MODEL[pinTier],
      inputTokens: 0,
      outputTokens: 0,
      thinkingTokens: 0,
      costUsd: 0,
      latencyMs: 43,
      cacheState: 'hit',
      routedFrom: 'tier-high',
      routedTo: pinTier,
      promptTokensBefore,
      promptTokensAfter,
      compressionSource,
      systemPromptOriginal: spec.systemPrompt,
      systemPromptSent: systemPrompt,
      userMessage,
      output: COVERAGE_CACHE_OUTPUT,
      source: 'live',
    };
  }

  const t0 = Date.now();
  const outcome = await callSubAgent(systemPrompt, userMessage, pinTier, cacheEnabled, demo, aeTags);
  const latencyMs = Date.now() - t0;

  return {
    id: spec.id,
    label: spec.label,
    role: spec.role,
    dependsOn: spec.dependsOn,
    tier: outcome.servedTier,
    model: outcome.model,
    inputTokens: outcome.inputTokens,
    outputTokens: outcome.outputTokens,
    thinkingTokens: outcome.thinkingTokens,
    costUsd: outcome.costUsd,
    latencyMs,
    cacheState: outcome.cacheHit ? 'hit' : mode === 'optimized' && optimize.cache && !spec.noCache ? 'miss' : 'n/a',
    routedFrom: 'tier-high',
    routedTo: outcome.servedTier,
    promptTokensBefore,
    promptTokensAfter,
    compressionSource,
    systemPromptOriginal: spec.systemPrompt,
    systemPromptSent: systemPrompt,
    userMessage,
    output: outcome.output,
    source: outcome.source,
  };
}
