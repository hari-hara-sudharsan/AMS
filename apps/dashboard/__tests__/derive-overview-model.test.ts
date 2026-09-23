import { describe, expect, it } from 'vitest'
import {
  agentsInGroup,
  deriveOverviewModel,
  HIDDEN_KINDS,
  type OverviewModelInputs,
} from '@/features/overview/lib/deriveOverviewModel'
import type {
  ActionItemRow,
  AgentCoverageItem,
  AgentGuardrailCoverageResponse,
  BudgetVersion,
  CostPerTaskResponse,
  ModelDistributionResponse,
  TagComplianceResponse,
} from '@/lib/types'

/**
 * Behaviour lock for the overview's derived-values block, extracted from
 * OverviewView into a pure function (ADR-0010 Phase 4). These assert the rules
 * that were previously only observable by rendering the whole page.
 *
 * Savings are driven through `payload.savings_band.mid`, which lib/savings.ts
 * treats as the canonical point estimate — that keeps the arithmetic here
 * deterministic instead of depending on the pricing-fallback path.
 */

function item(over: Partial<ActionItemRow> & { savingsYr?: number } = {}): ActionItemRow {
  const { savingsYr, ...rest } = over
  return {
    id: rest.id ?? Math.random().toString(36).slice(2),
    project_id: 'p1',
    kind: 'prompt_compress',
    scope: {},
    est_savings_usd_yr: null,
    quality_risk: 'none',
    status: 'open',
    payload: savingsYr != null ? { savings_band: { mid: savingsYr } } : {},
    created_at: null,
    resolved_at: null,
    ...rest,
  } as ActionItemRow
}

const cpt = (total: number, tasks: number, fallback: number | null = null): CostPerTaskResponse => ({
  project: 'p1', feature: 'all', window_from: 'A', window_to: 'B',
  cost_per_task_usd: fallback, total_cost_usd: total, task_count: tasks, truncated: false,
})

const agent = (name: string, cost: number, risk: AgentCoverageItem['risk_level']): AgentCoverageItem => ({
  agent_name: name, task_count: 1, cost_usd: cost,
  guardrail_breach_count: 0, breach_rate_pct: 0, risk_level: risk,
})

const guardrail = (agents: AgentCoverageItem[]): AgentGuardrailCoverageResponse => ({
  project: 'p1', window_from: 'A', window_to: 'B', agents,
  total_agents: agents.length, agents_with_breaches: 0, coverage_pct: 0, truncated: false,
})

const tagComp = (over: Partial<TagComplianceResponse> = {}): TagComplianceResponse => ({
  project: 'p1', window_from: 'A', window_to: 'B',
  total_task_count: 0, tagged_task_count: 0, untagged_task_count: 0,
  tagged_pct: 0, untagged_pct: 0, total_cost_usd: 0, tagged_cost_usd: 0,
  dark_spend_usd: 0, dark_spend_pct: 0,
  by_team: [], by_agent: [], by_environment: [], truncated: false,
  ...over,
})

const team = (name: string, cost: number) => ({
  team: name, cost_usd: cost, task_count: 1, pct_of_total: 0, tagged_pct: 100,
})

const modelDist = (models: ModelDistributionResponse['models']): ModelDistributionResponse => ({
  project: 'p1', window_from: 'A', window_to: 'B', models,
})

/** Frontier share is a share of SPEND (cost_usd), not of call volume. */
const model = (name: string, costUsd: number) => ({
  model: name, call_count: 1, cost_usd: costUsd, pct_calls: 0,
})

function inputs(over: Partial<OverviewModelInputs> = {}): OverviewModelInputs {
  return {
    cpt: null, openActions: [], guardrail: null, budgets: null,
    tagComp: null, momTeam: {}, modelDist: null, isLoading: false,
    ...over,
  }
}

describe('deriveOverviewModel — spend KPIs', () => {
  it('derives cost/task from the displayed total so the two cards agree', () => {
    const m = deriveOverviewModel(inputs({ cpt: cpt(300, 4, 999) }))
    expect(m.totalSpend).toBe(300)
    expect(m.taskCount).toBe(4)
    expect(m.costPerTask).toBe(75)   // 300/4, NOT the 999 backend fallback
  })

  it('falls back to the backend cost_per_task_usd when there are no tasks', () => {
    expect(deriveOverviewModel(inputs({ cpt: cpt(0, 0, 1.25) })).costPerTask).toBe(1.25)
  })

  it('reports zeroes rather than throwing when cpt is missing', () => {
    const m = deriveOverviewModel(inputs())
    expect(m.totalSpend).toBe(0)
    expect(m.taskCount).toBe(0)
    expect(m.costPerTask).toBeNull()
  })
})

describe('deriveOverviewModel — hidden kinds', () => {
  it('excludes governance_gap and runaway_risk from the waste total', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [
        item({ kind: 'prompt_compress', savingsYr: 1000 }),
        item({ kind: 'governance_gap', savingsYr: 5000 }),
        item({ kind: 'runaway_risk', savingsYr: 7000 }),
      ],
    }))
    expect(m.annualWaste).toBe(1000)
  })

  it('excludes hidden kinds from opportunity groups', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [
        item({ kind: 'prompt_compress', savingsYr: 10 }),
        item({ kind: 'governance_gap', savingsYr: 5000 }),
      ],
    }))
    expect(m.opportunityGroups.map(g => g.kind)).toEqual(['prompt_compress'])
  })

  it('still keeps hidden kinds in sortedActions (they are only hidden from the list/waste)', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [item({ kind: 'prompt_compress' }), item({ kind: 'runaway_risk' })],
    }))
    expect(m.sortedActions).toHaveLength(2)
  })

  it('HIDDEN_KINDS is exactly the two documented kinds', () => {
    expect([...HIDDEN_KINDS].sort()).toEqual(['governance_gap', 'runaway_risk'])
  })
})

describe('deriveOverviewModel — opportunity ranking', () => {
  it('ranks priced opportunities before unpriced ones', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [
        item({ id: 'unpriced', kind: 'enable_cache' }),
        item({ id: 'priced', kind: 'prompt_compress', savingsYr: 500 }),
      ],
    }))
    expect(m.sortedActions[0].id).toBe('priced')
  })

  it('sums savings per kind and ranks priced groups first', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [
        item({ kind: 'enable_cache' }),
        item({ kind: 'prompt_compress', savingsYr: 100 }),
        item({ kind: 'prompt_compress', savingsYr: 250 }),
      ],
    }))
    expect(m.opportunityGroups[0].kind).toBe('prompt_compress')
    expect(m.opportunityGroups[0].totalYr).toBe(350)
    expect(m.opportunityGroups[0].items).toHaveLength(2)
    expect(m.opportunityGroups[1].kind).toBe('enable_cache')
    expect(m.opportunityGroups[1].totalYr).toBe(0)
  })

  it('counts only opportunities above the $120k/yr critical threshold', () => {
    const m = deriveOverviewModel(inputs({
      openActions: [
        item({ savingsYr: 120_001 }),
        item({ savingsYr: 120_000 }),   // boundary is exclusive
        item({ savingsYr: 10 }),
      ],
    }))
    expect(m.criticalCount).toBe(1)
  })
})

describe('agentsInGroup', () => {
  it('counts distinct agent names from item scopes', () => {
    expect(agentsInGroup([
      item({ scope: { agent_name: 'a' } }),
      item({ scope: { agent_name: 'b' } }),
      item({ scope: { agent_name: 'a' } }),
    ])).toBe(2)
  })

  it('falls back to the item count when no scope carries an agent name', () => {
    expect(agentsInGroup([item(), item(), item()])).toBe(3)
  })

  it('ignores blank agent names', () => {
    expect(agentsInGroup([item({ scope: { agent_name: '   ' } }), item()])).toBe(2)
  })
})

describe('deriveOverviewModel — guardrails and runaway banner', () => {
  it('counts only HIGH-risk agents and takes the max cost across all of them', () => {
    const m = deriveOverviewModel(inputs({
      guardrail: guardrail([
        agent('a', 10, 'HIGH'),
        agent('b', 90, 'LOW'),
        agent('c', 20, 'HIGH'),
      ]),
    }))
    expect(m.flaggedAgents).toBe(2)
    expect(m.maxRunawayCost).toBe(90)
  })

  it('suppresses the runaway banner while loading', () => {
    const g = guardrail([agent('a', 1, 'HIGH')])
    expect(deriveOverviewModel(inputs({ guardrail: g, isLoading: true })).showRunawayBanner).toBe(false)
    expect(deriveOverviewModel(inputs({ guardrail: g, isLoading: false })).showRunawayBanner).toBe(true)
  })
})

describe('deriveOverviewModel — team and agent tables', () => {
  it('sorts teams by spend and joins monthly team budgets plus MoM', () => {
    const budgets: BudgetVersion[] = [
      { id: '1', scope_type: 'team', scope_value: 'core', limit_usd: 500, period: 'month', action: 'warn' },
      { id: '2', scope_type: 'team', scope_value: 'core', limit_usd: 999, period: 'day', action: 'warn' },
      { id: '3', scope_type: 'feature', scope_value: 'chat', limit_usd: 111, period: 'month', action: 'warn' },
    ]
    const m = deriveOverviewModel(inputs({
      tagComp: tagComp({ by_team: [team('small', 10), team('core', 400)] }),
      budgets,
      momTeam: { core: 0.25 },
    }))
    expect(m.teamRows.map(r => r.team)).toEqual(['core', 'small'])
    expect(m.teamRows[0].limit).toBe(500)     // month scope only, not the day budget
    expect(m.teamRows[0].mom).toBe(0.25)
    expect(m.teamRows[1].limit).toBeNull()
    expect(m.teamRows[1].mom).toBeNull()
  })

  it('takes the five most expensive agents', () => {
    const by_agent = Array.from({ length: 8 }, (_, i) => ({
      agent_name: `a${i}`, task_count: 1, cost_usd: i, tagged_pct: 100,
    }))
    const m = deriveOverviewModel(inputs({ tagComp: tagComp({ by_agent }) }))
    expect(m.topAgents).toHaveLength(5)
    expect(m.topAgents.map(a => a.agent_name)).toEqual(['a7', 'a6', 'a5', 'a4', 'a3'])
  })
})

describe('deriveOverviewModel — frontier share thresholds', () => {
  // classifyTierWithProvider buckets gpt-5.6-sol as frontier and -luna as mid,
  // and weighs them by SPEND — so these are dollars, not calls.
  const withFrontierShare = (frontierUsd: number, otherUsd: number) =>
    deriveOverviewModel(inputs({
      modelDist: modelDist([model('gpt-5.6-sol', frontierUsd), model('gpt-5.6-luna', otherUsd)]),
    }))

  it('is healthy below 50%', () => {
    const m = withFrontierShare(4, 6)
    expect(m.frontierPct).toBe(40)
    expect(m.frontierState).toBe('healthy')
  })

  it('is approaching at exactly 50%', () => {
    expect(withFrontierShare(5, 5).frontierState).toBe('approaching')
  })

  it('is still approaching at exactly 60%', () => {
    expect(withFrontierShare(6, 4).frontierState).toBe('approaching')
  })

  it('is over above 60%', () => {
    expect(withFrontierShare(7, 3).frontierState).toBe('over')
  })

  it('treats a missing distribution as healthy rather than throwing', () => {
    const m = deriveOverviewModel(inputs())
    expect(m.frontierPct).toBe(0)
    expect(m.frontierState).toBe('healthy')
  })
})

describe('deriveOverviewModel — purity', () => {
  it('does not mutate the caller\'s openActions array', () => {
    const openActions = [item({ id: 'b', savingsYr: 1 }), item({ id: 'a', savingsYr: 900 })]
    const before = openActions.map(a => a.id)
    deriveOverviewModel(inputs({ openActions }))
    expect(openActions.map(a => a.id)).toEqual(before)
  })

  it('returns an equal model for equal inputs', () => {
    const args = inputs({ cpt: cpt(10, 2), openActions: [item({ savingsYr: 5 })] })
    expect(deriveOverviewModel(args)).toEqual(deriveOverviewModel(args))
  })
})
