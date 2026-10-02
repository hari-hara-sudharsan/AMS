import type { ActionItemRow } from './types'

const SAMPLE_PROJECT = 'insurance-claims'

function withProject(projectId: string, items: ActionItemRow[]): ActionItemRow[] {
  if (!projectId) return items
  return items.map((i) => ({ ...i, project_id: projectId }))
}

/** Illustrative portfolio when Action Item Engine is not running (sample workspace). */
function baseOpenItems(): ActionItemRow[] {
  const created = '2026-01-15T12:00:00.000Z'
  return [
    {
      id: 'sample-enable-cache-coverage',
      project_id: SAMPLE_PROJECT,
      kind: 'enable_cache',
      scope: {
        agent_name: 'Coverage Verification',
        team: 'Claims Ops',
        feature: 'coverage-check',
        rationale:
          'Repeated policy lookups for the same coverage terms — semantic cache would eliminate ~38% of model calls on this agent.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'eval_required',
      status: 'open',
      payload: {
        savings_band: { low: 4200, mid: 6800, high: 9100 },
        repeated_intent_rate: 0.38,
        sample_size: 1240,
      },
      created_at: created,
      resolved_at: null,
    },
    {
      id: 'sample-model-downgrade-intake',
      project_id: SAMPLE_PROJECT,
      kind: 'model_downgrade',
      scope: {
        agent_name: 'Claim Intake',
        team: 'Claims Ops',
        feature: 'intake',
        model: 'tier-high',
        rationale:
          'Structured extraction runs on tier-high; routing to tier-low preserves quality on this workflow.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'eval_required',
      status: 'open',
      payload: {
        savings_band: { low: 8200, mid: 12400, high: 16800 },
        current_model: 'tier-high',
        recommended_model: 'tier-low',
        sample_size: 890,
      },
      created_at: created,
      resolved_at: null,
    },
    {
      id: 'sample-prompt-compress-settlement',
      project_id: SAMPLE_PROJECT,
      kind: 'prompt_compress',
      scope: {
        agent_name: 'Settlement Advisor',
        team: 'Claims Ops',
        feature: 'settlement',
        rationale: 'System prompt is 2,840 tokens — LLMLingua-2 can compress ~45% with stable ROUGE-L.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'none',
      status: 'open',
      payload: {
        savings_band: { low: 2100, mid: 3600, high: 4800 },
        prompt_tokens: 2840,
        sample_size: 560,
      },
      created_at: created,
      resolved_at: null,
    },
    {
      id: 'sample-batch-reporting',
      project_id: SAMPLE_PROJECT,
      kind: 'batch_candidate',
      scope: {
        agent_name: 'Reporting Summary',
        team: 'Claims Ops',
        feature: 'reporting',
        rationale: 'Nightly batch window available — async batch tier cuts cost on non-urgent summaries.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'none',
      status: 'open',
      payload: {
        savings_band: { low: 900, mid: 1500, high: 2200 },
        sample_size: 320,
      },
      created_at: created,
      resolved_at: null,
    },
    {
      id: 'sample-reasoning-effort',
      project_id: SAMPLE_PROJECT,
      kind: 'reasoning_effort_tuning',
      scope: {
        agent_name: 'Fraud Triage',
        team: 'Risk',
        feature: 'fraud-triage',
        rationale: 'Reasoning effort pinned high on simple triage paths — tune down on low-complexity cases.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'eval_required',
      status: 'open',
      payload: {
        savings_band: { low: 1800, mid: 2900, high: 4100 },
        sample_size: 410,
      },
      created_at: created,
      resolved_at: null,
    },
    {
      id: 'sample-multi-agent-context',
      project_id: SAMPLE_PROJECT,
      kind: 'multi_agent_context_optimization',
      scope: {
        agent_name: 'Orchestrator',
        team: 'Platform',
        feature: 'orchestration',
        rationale: 'Duplicate claim context re-sent across 4 sub-agent hops — trim shared context bundle.',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'eval_required',
      status: 'open',
      payload: {
        savings_band: { low: 3200, mid: 5100, high: 7400 },
        hop_count: 4,
        sample_size: 180,
      },
      created_at: created,
      resolved_at: null,
    },
  ]
}

function baseAppliedItems(): ActionItemRow[] {
  return [
    {
      id: 'sample-applied-compress-intake',
      project_id: SAMPLE_PROJECT,
      kind: 'prompt_compress',
      scope: {
        agent_name: 'Claim Intake',
        team: 'Claims Ops',
        feature: 'intake',
      },
      est_savings_usd_yr: 0,
      quality_risk: 'none',
      status: 'applied',
      payload: {
        savings_band: { low: 1400, mid: 2400, high: 3100 },
        applied_at: '2026-01-10T09:00:00.000Z',
      },
      created_at: '2026-01-08T12:00:00.000Z',
      resolved_at: '2026-01-10T09:00:00.000Z',
    },
  ]
}

export function listSampleWorkspaceActionItems(
  projectId: string,
  status: string,
): ActionItemRow[] {
  const normalizedStatus = status || 'open'
  const pool =
    normalizedStatus === 'applied'
      ? baseAppliedItems()
      : normalizedStatus === 'open'
        ? baseOpenItems()
        : [...baseOpenItems(), ...baseAppliedItems()].filter((i) => i.status === normalizedStatus)

  return withProject(projectId, pool)
}

export function getSampleWorkspaceActionItemById(
  id: string,
  projectId: string,
): ActionItemRow | null {
  const all = [...baseOpenItems(), ...baseAppliedItems()]
  const hit = all.find((i) => i.id === id)
  if (!hit) return null
  return withProject(projectId, [hit])[0]
}
