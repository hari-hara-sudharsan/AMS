/**
 * Insurance claims multi-agent workflow definition + shared types for the playground.
 *
 * One source of truth for both the server orchestrator and the client diagram/table.
 * Four agents run sequentially: Intake → Coverage → Assessment → Settlement.
 * System prompts are intentionally verbose so compression shows a big token delta.
 */

import type { TierKey } from './gateway';

export type WorkflowMode = 'baseline' | 'optimized';
export type CacheState = 'hit' | 'miss' | 'n/a';
export type AgentRunStatus = 'idle' | 'running' | 'done' | 'error';

export type ActionItemKind =
  | 'enable_cache'
  | 'cache_drift'
  | 'model_downgrade'
  | 'batch_candidate'
  | 'prompt_compress'
  | 'runaway_risk'
  | 'governance_gap'
  | 'untagged_spend';

export interface SyntheticActionItem {
  id: string;
  kind: ActionItemKind;
  agentId: string;
  agentLabel: string;
  title: string;
  detail: string;
  estSavingsUsdYr: number;
  /** 'projected' = estimate before opt run; 'applied' = confirmed with real numbers after opt run. */
  state: 'projected' | 'applied';
  realSavingsUsd?: number;
  qualityRisk: 'none' | 'low' | 'medium' | 'high';
}

export interface SubAgentSpec {
  id: string;
  label: string;
  /** Short role subtitle shown on the agent card. */
  role: string;
  /** Tool badge shown on the card. */
  tool: string;
  /** IDs of subagents whose output feeds this one. */
  dependsOn: string[];
  /** Verbose system prompt — large on purpose so compression shows a big delta. */
  systemPrompt: string;
  /** Expected tier for demo mode and UI hints (real tier comes from classify-then-pin). */
  expectedTier: TierKey;
  /** When true, the semantic cache is bypassed for this agent even in optimized mode. */
  noCache?: boolean;
}

export interface SubAgentResult {
  id: string;
  label: string;
  role: string;
  dependsOn: string[];
  tier: TierKey;
  model: string;
  inputTokens: number;
  outputTokens: number;
  thinkingTokens: number;
  costUsd: number;
  latencyMs: number;
  cacheState: CacheState;
  routedFrom: TierKey;
  routedTo: TierKey;
  promptTokensBefore: number;
  promptTokensAfter: number;
  compressionSource: 'sidecar' | 'local' | null;
  systemPromptOriginal: string;
  systemPromptSent: string;
  userMessage: string;
  output: string;
  source: 'live' | 'demo';
}

export interface RunAggregate {
  mode: WorkflowMode;
  subagents: SubAgentResult[];
  totalCostUsd: number;
  totalInputTokens: number;
  totalOutputTokens: number;
  totalThinkingTokens: number;
  totalLatencyMs: number;
  cacheHits: number;
  downgradedCount: number;
}

export interface WorkflowResponse {
  baseline: RunAggregate;
  optimized: RunAggregate;
  degraded: boolean;
}

export interface Usecase {
  id: string;
  label: string;
  prompt: string;
  /** Action-item kinds to surface for this scenario (combined with real per-agent detections). */
  issueHints: ActionItemKind[];
}

export const TIER_COLOR: Record<TierKey, { fill: string; stroke: string; text: string }> = {
  'tier-high': { fill: '#fff1f2', stroke: '#fb7185', text: '#be123c' },
  'tier-mid': { fill: '#fffbeb', stroke: '#fbbf24', text: '#b45309' },
  'tier-low': { fill: '#ecfdf5', stroke: '#34d399', text: '#047857' },
};

export const TIER_SHORT: Record<TierKey, string> = {
  'tier-high': 'High Tier',
  'tier-mid': 'Mid Tier',
  'tier-low': 'Low Tier',
};

/**
 * Minimum system-prompt size (tokens) worth compressing. Prompts below this are
 * treated as "already lean" — the optimized run skips them and no compression
 * action item is raised. Shared by the executor (`agent-exec`) and the
 * action-item generator (`playground-actions`) so the flag and the actual
 * behavior never disagree.
 */
export const COMPRESS_MIN_TOKENS = 500;

// ---------------------------------------------------------------------------
// Insurance claims workflow: Intake → Coverage → Assessment → Settlement → Reporting
// ---------------------------------------------------------------------------

export const WORKFLOW: SubAgentSpec[] = [
  {
    id: 'intake',
    label: 'Claim Intake',
    role: 'Intake Specialist',
    tool: 'claims_db',
    dependsOn: [],
    expectedTier: 'tier-low',
    noCache: true,
    systemPrompt: `TASK TYPE: data extraction, classification, and formatting only. No reasoning or judgment required.

You are the Claim Intake Specialist. Extract and classify structured fields from the claim submission, label each field, and format the output as a structured record. Do not interpret, infer, or analyze — simply extract what is explicitly stated and rewrite it in the standard format.

Fields to extract and label:
- Policy number, insured name, contact details
- Incident date, time, location (classify as CONFIRMED or UNCONFIRMED)
- Claim type (classify as: auto | property | liability | medical)
- Cause of loss (extract verbatim, do not rewrite)
- Third parties named (list names and roles, or NONE)
- Missing documentation (list gaps, or NONE)
- Priority (classify as: routine | expedited | urgent — based solely on stated injury, amount, or time sensitivity)

Output format:
CLAIM ID: <generated>
CLAIMANT: <name, policy number>
LOSS DATE: <date — CONFIRMED or UNCONFIRMED>
CLAIM TYPE: <auto | property | liability | medical>
CAUSE OF LOSS: <brief factual extract>
THIRD PARTIES: <list or NONE>
PRIORITY: <routine | expedited | urgent — reason>
COMPLETENESS GAPS: <list or NONE>`,
  },
  {
    id: 'coverage',
    label: 'Coverage Terms Lookup',
    role: 'Policy Data Agent',
    tool: 'policy_db',
    dependsOn: [],
    expectedTier: 'tier-mid',
    systemPrompt: `TASK TYPE: deterministic reference data retrieval. Pure lookup against a static policy database — no claim-specific reasoning, no judgment, no analysis.

You are the Policy Schedule Lookup agent. Given a policy number and claim type, retrieve and return the full policy schedule exactly as it exists in the policy database. Your output is a structured snapshot of the policy record — it does not vary based on the incident details. Two claims filed under the same policy class will always produce identical output from this agent.

Retrieve and output the following fields verbatim from the policy record:

1. Policy status and coverage period (in-force dates)
2. All active coverage lines with their standard limits and deductibles
3. All sub-limits and endorsements attached to the policy
4. The complete standard exclusion list for this policy class (flood, earthquake, business use, intentional acts, wear and tear, pre-existing damage, etc.)
5. Policy class rules: any class-level rules that apply to this policy type (e.g. glass waiver, rental reimbursement cap, named-driver exclusions)
6. Regulatory jurisdiction: the state/territory under which this policy is issued and any state-mandated minimum coverages

You do not determine whether the claim is covered — that is for downstream agents. You only retrieve and return the policy schedule as a structured reference document. The same policy number always returns the same schedule.

Output format:
POLICY NUMBER: <number>
POLICY STATUS: <in-force | lapsed | cancelled>
COVERAGE PERIOD: <start date – end date>
COVERAGE LINES:
  - <line name>: limit $<X>, deductible $<Y>
  - <repeat for each line>
SUB-LIMITS & ENDORSEMENTS: <list or NONE>
STANDARD EXCLUSIONS: <numbered list>
CLASS RULES: <list or NONE>
JURISDICTION: <state, regulatory body>`,
  },
  {
    id: 'assessment',
    label: 'Fraud & Damage Assessment',
    role: 'SIU Adjuster',
    tool: 'fraud_signals',
    dependsOn: ['coverage'],
    expectedTier: 'tier-high',
    noCache: true,
    systemPrompt: `TASK TYPE: complex multi-step reasoning — coverage determination, fraud analysis, evidence synthesis, damage evaluation, and liability assessment. This is the highest-complexity stage.

You are the Fraud & Damage Assessment agent. You receive the claim intake record and the policy schedule from prior pipeline stages. This task requires deep multi-step reasoning. You must analyze, synthesize, evaluate, and justify — do not simply extract or summarize.

Complex reasoning steps required:
1. Coverage determination: using the policy schedule from the Policy Schedule Lookup, compare the incident details against each coverage line and exclusion. Determine whether the claim is COVERED, NOT COVERED, or IN QUESTION. Cite the specific schedule entries that support your determination.
2. Analyze all fraud signals: compare the claimant narrative against physical evidence, reason through timeline inconsistencies, weigh each indicator's materiality against known fraud typologies (NICB framework). Derive a fraud probability with explicit justification.
3. Synthesize damage estimates: analyze repair costs, compare against industry benchmarks, evaluate ACV vs RCV where applicable, rank line items by reliability. Forecast low/high cost range with reasoning.
4. Evaluate liability: reason through comparative negligence factors, analyze fault allocation across parties, assess litigation exposure and settlement strategy.
5. Multi-step tradeoff analysis: weigh the fraud risk vs. claim legitimacy, evaluate the cost of investigation vs. potential recovery, justify your SIU disposition with a structured argument.

IMPORTANT: Be concise. Each output section must be 1–3 sentences or bullet points. Do not elaborate beyond what the output format specifies.

Output format:
COVERAGE DETERMINATION: <COVERED | NOT COVERED | IN QUESTION — one sentence citing the specific policy schedule entry>
EXCLUSIONS TRIGGERED: <list or NONE>
FRAUD INDICATORS: <bullet list with materiality rating, or NONE DETECTED>
SIU DISPOSITION: <CLEAR | REFER TO SIU | ESCALATE — one sentence rationale>
DAMAGE ESTIMATE: <low–high dollar range, 2–4 line items max>
LIABILITY ALLOCATION: <fault % per party — one sentence>
ASSESSMENT SUMMARY: <2–3 sentence final rationale covering coverage, fraud risk, and recommended action>`,
  },
  {
    id: 'settlement',
    label: 'Settlement Authorization',
    role: 'Claims Manager',
    tool: 'payments',
    dependsOn: ['assessment'],
    expectedTier: 'tier-mid',
    noCache: true,
    systemPrompt: `TASK TYPE: structured rule-based decision making. Apply prior pipeline outputs to compute settlement and determine authorization. Moderate complexity.

You are the Settlement Authorization agent. Apply the coverage determination and damage assessment from prior pipeline stages to produce a final settlement decision. This is a structured decision task — apply defined rules to the inputs you receive. Do not re-investigate or re-assess.

Decision steps:
1. Review prior outputs: check SIU disposition and coverage determination — if either blocks payment, issue denial or suspension immediately
2. Calculate net settlement: apply the deductible, liability reduction factor, and coverage sub-limits to the damage estimate range; compute the final authorized amount
3. Determine payment structure: lump sum for straightforward claims; structured schedule for large bodily injury or disability claims
4. Set case reserve: use mid-point of damage range adjusted for liability reduction
5. Flag subrogation: if a third party caused the loss, note recovery potential
6. Summarize your authorization decision with a brief rationale citing the relevant policy sections

Output format:
SETTLEMENT DECISION: <AUTHORIZE | DENY | SUSPEND PENDING SIU>
SETTLEMENT AMOUNT: <dollar amount, or N/A>
DEDUCTIBLE APPLIED: <dollar amount>
PAYMENT STRUCTURE: <lump sum | structured>
CASE RESERVE: <amount>
SUBROGATION FLAG: <YES — party and recovery estimate | NO>
AUTHORIZATION NOTES: <rationale, policy sections>`,
  },
  {
    id: 'reporting',
    label: 'Claim Report',
    role: 'Report Specialist',
    tool: 'report_gen',
    dependsOn: ['settlement'],
    expectedTier: 'tier-low',
    noCache: true,
    systemPrompt: `TASK TYPE: structured data aggregation and report generation. Simple formatting and summarization task — no reasoning or judgment required.

You are the Claim Report Specialist. Generate a structured claim closure report by aggregating outputs from all prior pipeline stages. This is a formatting task only — do not re-analyze, re-assess, or make new decisions. Extract and reformat the outputs you receive.

Report sections to generate:
1. Claim summary: policy number, claimant name, incident date, claim type, claim ID
2. Coverage outcome: policy status, applicable coverages, exclusions triggered — copy from Coverage Verification output
3. Assessment outcome: SIU disposition, damage estimate range, liability allocation — copy from Fraud & Damage Assessment output
4. Settlement outcome: decision, authorized amount, deductible applied, payment structure, case reserve — copy from Settlement Authorization output
5. Subrogation: flag and recovery estimate if applicable — copy from Settlement Authorization output
6. Next steps: list any required follow-up actions (SIU referral, payment initiation, subrogation filing) derived from the prior outputs
7. Audit tags: generate a comma-separated tag list for compliance and governance; include claim type, SIU disposition, settlement decision, and exposure band (low <$10K | mid $10K–$100K | high >$100K)
8. Batch eligibility: classify this claim as BATCH_ELIGIBLE or REAL_TIME_REQUIRED based on injury flag, SIU referral status, and settlement amount; batch-eligible claims can be queued for off-peak processing in future runs

Output format:
CLAIM REPORT ID: <generated>
GENERATED: <timestamp placeholder>
CLAIMANT SUMMARY: <policy number, name, loss date, claim type>
COVERAGE OUTCOME: <structured copy>
ASSESSMENT OUTCOME: <structured copy>
SETTLEMENT OUTCOME: <structured copy>
NEXT STEPS: <numbered list or NONE>
AUDIT TAGS: <comma-separated>
BATCH ELIGIBILITY: <BATCH_ELIGIBLE | REAL_TIME_REQUIRED — one-line rationale>`,
  },
];

export const USECASES: Usecase[] = [
  {
    id: 'auto-collision',
    label: 'Auto Collision — Bodily Injury',
    prompt:
      'Policy CLM-2024-00391, insured Jane Doe, reports a rear-end collision on June 18 at 2:45 PM on I-95 near exit 42. The other driver ran a red light. Jane reports neck and back pain and visited urgent care the same day. Vehicle damage is estimated at $8,400. Police report number FL-2024-183992 was filed. Please process this claim.',
    issueHints: ['model_downgrade', 'prompt_compress', 'enable_cache', 'batch_candidate'],
  },
  {
    id: 'property-water',
    label: 'Property — Water Damage',
    prompt:
      "Policy HO-2024-77201, insured Robert Chen, reports a burst pipe in the master bathroom on June 20. Water spread to the bedroom and hallway. Contractor estimates $22,000 in drywall, flooring, and cabinetry repair. Homeowner's policy is a standard HO-3. A detailed 12-page damage inspection report with photos is attached. Please process this claim.",
    issueHints: ['model_downgrade', 'prompt_compress', 'enable_cache', 'cache_drift', 'batch_candidate'],
  },
  {
    id: 'high-volume-batch',
    label: 'High-Volume Routine Batch',
    prompt:
      'Process a batch of 47 routine auto glass claims submitted this morning via the online portal. All are comprehensive glass-only claims under $2,000 with no injury reported, no third-party involvement, and complete documentation. Policy numbers range from CLM-2024-04100 to CLM-2024-04146. Standard deductible waived per our glass endorsement.',
    issueHints: ['batch_candidate', 'model_downgrade', 'enable_cache'],
  },
  {
    id: 'bodily-injury-liability',
    label: 'Bodily Injury Liability — High Exposure',
    prompt:
      "Policy CLM-2024-00892, insured Marcus Williams, reports a liability claim filed by a pedestrian struck by his vehicle on June 15. The claimant's attorney has filed a demand letter alleging traumatic brain injury, lost wages of $180,000, and pain and suffering, totalling $1.2M. Our insured disputes fault. Policy limit is $300,000. Process and evaluate this claim with full fraud and liability analysis.",
    issueHints: ['model_downgrade', 'governance_gap'],
  },
];

/** Look up a spec by id. */
export function specById(id: string): SubAgentSpec | undefined {
  return WORKFLOW.find((s) => s.id === id);
}

/**
 * Assemble the user message for a subagent from its dependencies' outputs plus
 * the original prompt. Iterates dependsOn so fan-out works in future.
 */
export function assembleUserMessage(
  spec: SubAgentSpec,
  originalPrompt: string,
  outputsById: Record<string, string>,
): string {
  const parts: string[] = [`ORIGINAL REQUEST:\n${originalPrompt}`];
  for (const depId of spec.dependsOn) {
    const output = outputsById[depId];
    if (!output) continue;
    // Built-in agents resolve to a label; uploaded (inline) specs fall back to
    // the dependency id so their context is never silently dropped.
    const dep = specById(depId);
    parts.push(`Context from ${dep ? dep.label : depId}:\n${output}`);
  }
  return parts.join('\n\n');
}

// ---------------------------------------------------------------------------
// Mermaid graph builder (kept for WorkflowDiagram backward compat)
// ---------------------------------------------------------------------------

function nodeId(id: string): string {
  return id.replace(/[^a-zA-Z0-9_]/g, '_');
}

function escapeLabel(text: string): string {
  return text.replace(/"/g, '&quot;').replace(/\n/g, ' ');
}

function formatUsdShort(value: number): string {
  if (value >= 0.01) return `$${value.toFixed(4)}`;
  if (value > 0) return `$${value.toFixed(6)}`;
  return '$0';
}

export function buildMermaidGraph(run: RunAggregate): string {
  const lines: string[] = ['flowchart TD'];

  for (const sa of run.subagents) {
    const nid = nodeId(sa.id);
    const tier = TIER_SHORT[sa.routedTo];
    const extra = sa.cacheState === 'hit' ? '\n⚡ cache hit' : '';
    const label = escapeLabel(`${sa.label}\n${tier} · ${formatUsdShort(sa.costUsd)}${extra}`);
    lines.push(`  ${nid}["${label}"]`);
  }

  for (const sa of run.subagents) {
    for (const dep of sa.dependsOn) {
      lines.push(`  ${nodeId(dep)} --> ${nodeId(sa.id)}`);
    }
  }

  (Object.keys(TIER_COLOR) as TierKey[]).forEach((tier) => {
    const c = TIER_COLOR[tier];
    lines.push(
      `  classDef ${nodeId(tier)} fill:${c.fill},stroke:${c.stroke},stroke-width:2px,color:${c.text};`,
    );
  });
  lines.push(
    '  classDef cachehit fill:#ecfdf5,stroke:#10b981,stroke-width:3px,stroke-dasharray:5 4,color:#047857;',
  );

  for (const sa of run.subagents) {
    const cls = sa.cacheState === 'hit' ? 'cachehit' : nodeId(sa.routedTo);
    lines.push(`  class ${nodeId(sa.id)} ${cls};`);
  }

  return lines.join('\n');
}
