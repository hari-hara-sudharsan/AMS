import { PREVIEW_PROJECTS, type PreviewProject, type PreviewProjectKey } from './portfolio'
import type { PreviewPortfolioState } from './store'

export const SAMPLE_ORG_NAME = 'Northstar Enterprise'

export type WorkspacePeriod = '24h' | '7d' | '30d' | '90d'

/** Deterministic scale vs a 30-day baseline window. */
export function periodScale(period: WorkspacePeriod): number {
  switch (period) {
    case '24h':
      return 1 / 30
    case '7d':
      return 7 / 30
    case '30d':
      return 1
    case '90d':
      return 3
    default:
      return 1
  }
}

export function scaledMonthly(spend: number, period: WorkspacePeriod): number {
  return Math.round(spend * periodScale(period))
}

export function projectRiskLevel(score: number, state: PreviewPortfolioState): 'LOW' | 'MEDIUM' | 'HIGH' {
  let adj = score
  if (state.scenario === 'traffic_spike') adj += 8
  if (state.scenario === 'budget_breach') adj += 6
  if (state.optimizationApplied) adj -= 12
  if (adj >= 70) return 'HIGH'
  if (adj >= 50) return 'MEDIUM'
  return 'LOW'
}

export function projectRiskDrivers(p: PreviewProject, state: PreviewPortfolioState): string[] {
  const drivers: string[] = []
  if (p.requests > 800_000) drivers.push('High request concentration')
  if (p.primaryModel.includes('GPT-4.1') && !p.primaryModel.includes('mini')) {
    drivers.push('Model cost volatility')
  }
  if (p.cacheHitPct < 30) drivers.push('Low cache utilization')
  const util = budgetUtilization(p, state)
  if (util > 85) drivers.push('Elevated budget utilization')
  if (state.scenario === 'traffic_spike' && p.key === 'customer-support-copilot') {
    drivers.push('Peak-hour traffic')
  }
  if (drivers.length === 0) drivers.push('Stable workload profile')
  return drivers.slice(0, 4)
}

export function budgetUtilization(p: PreviewProject, state: PreviewPortfolioState): number {
  let util = (p.monthlyCostUsd / p.budgetUsd) * 100
  if (state.budgetBreachProject === p.key) util = 96
  if (state.optimizationApplied) util *= 0.92
  return Math.round(util * 10) / 10
}

export function mitigationForProject(p: PreviewProject): string {
  if (p.optimizationUsdMo >= 4000) return 'Adaptive model routing'
  if (p.cacheHitPct < 35) return 'Increase semantic cache coverage'
  return 'Review prompt and token budgets'
}

export function findProject(key: string): PreviewProject | undefined {
  return PREVIEW_PROJECTS.find((p) => p.key === key || p.name === key)
}

export function findProjectById(id: string): PreviewProject | undefined {
  return PREVIEW_PROJECTS.find((p) => p.id === id)
}

export type PlaygroundAnalysis = {
  intent: string
  complexity: string
  model: string
  estimatedCostUsd: number
  risk: string
  policy: string
  routing: string
  response: string
}

export function analyzePlaygroundPrompt(prompt: string): PlaygroundAnalysis {
  const p = prompt.toLowerCase()
  if (p.includes('classify') || p.includes('route') || p.includes('intent')) {
    return {
      intent: 'Classification / routing',
      complexity: 'Low',
      model: 'GPT-4.1-mini',
      estimatedCostUsd: 0.004,
      risk: 'Low',
      policy: 'PASS',
      routing: 'Approved',
      response:
        'Illustrative classification: intent=claims_inquiry, confidence=0.94, route=standard_queue. (Sample output — no live model was invoked.)',
    }
  }
  if (p.includes('reason') || p.includes('analyze') || p.includes('compare')) {
    return {
      intent: 'Complex reasoning',
      complexity: 'High',
      model: 'GPT-4.1',
      estimatedCostUsd: 0.062,
      risk: 'Medium',
      policy: 'REVIEW REQUIRED',
      routing: 'Pending approval',
      response:
        'Illustrative analysis: multi-step reasoning would run on frontier tier with governance review. (Sample output — no live model was invoked.)',
    }
  }
  if (p.includes('expensive') || p.includes('frontier')) {
    return {
      intent: 'High-cost generation',
      complexity: 'High',
      model: 'GPT-4.1',
      estimatedCostUsd: 0.084,
      risk: 'High',
      policy: 'REVIEW REQUIRED',
      routing: 'Held for policy review',
      response:
        'Illustrative response blocked pending cost optimization policy review. (Sample output — no live model was invoked.)',
    }
  }
  return {
    intent: 'Document summarization',
    complexity: 'Medium',
    model: 'Claude Sonnet',
    estimatedCostUsd: 0.018,
    risk: 'Low',
    policy: 'PASS',
    routing: 'Approved',
    response:
      'Illustrative summary: claim involves property damage with moderate complexity; next steps include document verification and adjuster review. (Sample output — no live model was invoked.)',
  }
}
