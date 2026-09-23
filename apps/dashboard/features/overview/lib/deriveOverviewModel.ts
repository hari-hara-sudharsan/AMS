/**
 * Pure derivation of everything the overview screen renders.
 *
 * Extracted verbatim from OverviewView's "Derived values" block (ADR-0010
 * Phase 4). No React, no fetching, no side effects — given the same inputs it
 * always returns the same model, which is what makes it directly unit-testable
 * without rendering the page or mocking the API.
 *
 * The component keeps owning state and fetching; it calls this once per render.
 */
import type {
  ActionItemRow,
  AgentGuardrailCoverageResponse,
  BudgetVersion,
  CostPerTaskResponse,
  ModelDistributionResponse,
  TagComplianceResponse,
} from '@/lib/types'
import { classifyTierWithProvider, effortSortScore } from '@/lib/format'
import { effectiveObservedSavings, effectiveSavingsYr } from '@/lib/savings'
import { CRITICAL_ANNUAL_USD, FRONTIER_APPROACH_PCT, FRONTIER_WARN_PCT } from './constants'

/**
 * Kinds excluded from the Overview opportunities list AND the waste card:
 * governance_gap belongs in the Governance page, not the quick overview;
 * runaway_risk is a tail-risk guardrail signal (Tail Risk page), not an
 * optimization lever we offer — it must not appear as a savings suggestion.
 */
export const HIDDEN_KINDS = new Set(['governance_gap', 'runaway_risk'])

export type FrontierState = 'healthy' | 'approaching' | 'over'

export interface OpportunityGroup {
  kind: string
  items: ActionItemRow[]
  totalYr: number
}

export type TeamRow = TagComplianceResponse['by_team'][number] & {
  limit: number | null
  mom: number | null
}

export interface OverviewModelInputs {
  cpt: CostPerTaskResponse | null
  openActions: ActionItemRow[]
  guardrail: AgentGuardrailCoverageResponse | null
  budgets: BudgetVersion[] | null
  tagComp: TagComplianceResponse | null
  momTeam: Record<string, number>
  modelDist: ModelDistributionResponse | null
  isLoading: boolean
}

export interface OverviewModel {
  totalSpend: number
  taskCount: number
  costPerTask: number | null
  annualWaste: number
  observedWaste: number
  flaggedAgents: number
  maxRunawayCost: number
  teamRows: TeamRow[]
  topAgents: TagComplianceResponse['by_agent']
  sortedActions: ActionItemRow[]
  criticalCount: number
  opportunityGroups: OpportunityGroup[]
  tierBreakdown: ReturnType<typeof classifyTierWithProvider>
  frontierPct: number
  frontierState: FrontierState
  showRunawayBanner: boolean
}

/**
 * Distinct agents impacted by a rule group — counts unique scope.agent_name, and
 * falls back to the item count when scopes carry no agent name (truer to "N agents").
 */
export function agentsInGroup(items: ActionItemRow[]): number {
  const names = new Set(
    items
      .map(i => (i.scope as Record<string, unknown> | undefined)?.agent_name)
      .filter((v): v is string => typeof v === 'string' && v.trim() !== ''),
  )
  return names.size > 0 ? names.size : items.length
}

export function deriveOverviewModel(input: OverviewModelInputs): OverviewModel {
  const { cpt, openActions, guardrail, budgets, tagComp, momTeam, modelDist, isLoading } = input

  // Use overview-v2/read-model spend for the KPI. Model usage is a separate
  // bucketed visualization and may temporarily be empty while it refreshes.
  const totalSpend = cpt?.total_cost_usd ?? 0
  const taskCount = cpt?.task_count ?? 0
  // Cost/task derived from the displayed total so the two cards stay consistent.
  const costPerTask = taskCount > 0 ? totalSpend / taskCount : (cpt?.cost_per_task_usd ?? null)

  // Use the shared effectiveSavingsYr (same as the Optimize Hub): falls back to
  // payload-derived savings when the stored est_savings_usd_yr is 0/null, so the
  // opportunities list and "recoverable/yr" match the Optimize tab.
  // Hidden kinds are excluded so the waste card always equals the sum of the
  // rows actually shown.
  const annualWaste = openActions
    .filter(a => !HIDDEN_KINDS.has(a.kind))
    .reduce((s, a) => s + effectiveSavingsYr(a), 0)
  // Real, non-projected total actually observed across each item's evaluation
  // window (no extrapolation) — shown alongside the projection so the
  // headline number isn't the only thing on screen.
  const observedWaste = openActions
    .filter(a => !HIDDEN_KINDS.has(a.kind))
    .reduce((s, a) => s + (effectiveObservedSavings(a)?.costUsd ?? 0), 0)

  const flaggedAgents = guardrail?.agents.filter(a => a.risk_level === 'HIGH').length ?? 0
  const maxRunawayCost = guardrail?.agents.reduce((max, a) => Math.max(max, a.cost_usd), 0) ?? 0

  const teamBudgets = budgets?.filter(b => b.scope_type === 'team' && b.period === 'month') ?? []
  const teamRows: TeamRow[] = (tagComp?.by_team ?? [])
    .sort((a, b) => b.cost_usd - a.cost_usd)
    .map(t => ({
      ...t,
      limit: teamBudgets.find(b => b.scope_value === t.team)?.limit_usd ?? null,
      mom: momTeam[t.team] ?? null,
    }))

  const topAgents = [...(tagComp?.by_agent ?? [])]
    .sort((a, b) => b.cost_usd - a.cost_usd)
    .slice(0, 5)

  // Show ALL opportunities, but rank the priced ones (real $ estimate) first,
  // then the unpriced ones (e.g. cache/batch the engine leaves at $0 because it
  // lacks a cost basis). Unpriced rows render an "est. pending" tag instead of a
  // misleading "$0/mo" — they still surface as opportunities.
  const sortedActions = [...openActions].sort((a, b) => {
    const sa = effectiveSavingsYr(a)
    const sb = effectiveSavingsYr(b)
    if ((sa > 0) !== (sb > 0)) return sb > 0 ? 1 : -1
    return effortSortScore(b.kind, sb) - effortSortScore(a.kind, sa)
  })

  const criticalCount = sortedActions.filter(a => effectiveSavingsYr(a) > CRITICAL_ANNUAL_USD).length

  // Group opportunities by rule (kind): each collapsed row shows the summed $/yr,
  // effort, and the distinct-agent count. Priced groups rank first.
  // Hidden kinds: see HIDDEN_KINDS above.
  const opportunityGroups = (() => {
    const map = new Map<string, OpportunityGroup>()
    for (const a of sortedActions) {
      if (HIDDEN_KINDS.has(a.kind)) continue
      const g = map.get(a.kind) ?? { kind: a.kind, items: [], totalYr: 0 }
      g.items.push(a)
      g.totalYr += effectiveSavingsYr(a)
      map.set(a.kind, g)
    }
    return [...map.values()].sort((x, y) => {
      if ((x.totalYr > 0) !== (y.totalYr > 0)) return y.totalYr > 0 ? 1 : -1
      return y.totalYr - x.totalYr
    })
  })()

  const tierBreakdown = classifyTierWithProvider(modelDist?.models ?? [])
  const frontierPct = tierBreakdown.frontierPct
  // Threshold state for the Frontier Share KPI + Model Tier Mix alarm:
  // healthy (<50%), approaching (50–60%), over (>60%).
  const frontierState: FrontierState =
    frontierPct > FRONTIER_WARN_PCT ? 'over'
      : frontierPct >= FRONTIER_APPROACH_PCT ? 'approaching'
        : 'healthy'

  const showRunawayBanner = !isLoading && flaggedAgents > 0

  return {
    totalSpend,
    taskCount,
    costPerTask,
    annualWaste,
    observedWaste,
    flaggedAgents,
    maxRunawayCost,
    teamRows,
    topAgents,
    sortedActions,
    criticalCount,
    opportunityGroups,
    tierBreakdown,
    frontierPct,
    frontierState,
    showRunawayBanner,
  }
}
