import {
  PREVIEW_MONTHLY_SPEND_BASE,
  PREVIEW_MONTHLY_SAVINGS,
  PREVIEW_PROJECTS,
  PREVIEW_TEAMS,
} from './portfolio'

const PROJECT_SPEND_TOLERANCE_USD = 120
const TEAM_SPEND_TOLERANCE_USD = 150

/** Development-time rollup checks for the illustrative enterprise portfolio. */
export function assertIllustrativePortfolioRollups(monthlySpendUsd = PREVIEW_MONTHLY_SPEND_BASE): void {
  const projectSum = PREVIEW_PROJECTS.reduce((sum, p) => sum + p.monthlyCostUsd, 0)
  if (Math.abs(projectSum - PREVIEW_MONTHLY_SPEND_BASE) > PROJECT_SPEND_TOLERANCE_USD) {
    throw new Error(
      `project spend sum ${projectSum} diverges from baseline ${PREVIEW_MONTHLY_SPEND_BASE}`,
    )
  }

  const teamSum = PREVIEW_TEAMS.reduce((sum, t) => sum + t.spendUsd, 0)
  if (Math.abs(teamSum - PREVIEW_MONTHLY_SPEND_BASE) > TEAM_SPEND_TOLERANCE_USD) {
    throw new Error(`team spend sum ${teamSum} diverges from baseline ${PREVIEW_MONTHLY_SPEND_BASE}`)
  }

  const optimizationSum = PREVIEW_PROJECTS.reduce((sum, p) => sum + p.optimizationUsdMo, 0)
  if (Math.abs(optimizationSum - PREVIEW_MONTHLY_SAVINGS) > 200) {
    throw new Error(
      `optimization sum ${optimizationSum} diverges from savings opportunity ${PREVIEW_MONTHLY_SAVINGS}`,
    )
  }

  if (Math.abs(monthlySpendUsd - PREVIEW_MONTHLY_SPEND_BASE) > PROJECT_SPEND_TOLERANCE_USD * 2) {
    throw new Error(`monthly spend ${monthlySpendUsd} is outside illustrative baseline band`)
  }
}

export function projectSpendShare(projectKey: string): number {
  const p = PREVIEW_PROJECTS.find((x) => x.key === projectKey)
  if (!p) return 0
  return p.monthlyCostUsd / PREVIEW_MONTHLY_SPEND_BASE
}
