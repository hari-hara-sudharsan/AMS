export const PREVIEW_MONTHLY_SPEND_BASE = 148_420
export const PREVIEW_MONTHLY_SPEND_OPTIMIZED = 121_740
export const PREVIEW_MONTHLY_SAVINGS = 26_680
export const PREVIEW_SAVINGS_PCT = 18.0
export const PREVIEW_TOKEN_BILLIONS = 1.82
export const PREVIEW_REQUESTS_M = 4.76
export const PREVIEW_COST_PER_1K = 31.18
export const PREVIEW_BUDGET_UTIL_BASE = 72.4
export const PREVIEW_OPPORTUNITIES = 12
export const PREVIEW_ACTIONS_INITIAL = 7

export type PreviewProjectKey =
  | 'customer-support-copilot'
  | 'claims-intelligence'
  | 'document-intelligence'
  | 'fraud-detection-assistant'
  | 'engineering-copilot'
  | 'marketing-intelligence'
  | 'supply-chain-assistant'
  | 'enterprise-search'
  | 'risk-analyst'
  | 'finance-copilot'

export interface PreviewProject {
  key: PreviewProjectKey
  id: string
  name: string
  owner: string
  team: string
  primaryModel: string
  monthlyCostUsd: number
  requests: number
  inputTokensM: number
  outputTokensM: number
  budgetUsd: number
  latencyP95Ms: number
  errorRatePct: number
  cacheHitPct: number
  riskScore: number
  efficiencyScore: number
  trendPct: number
  optimizationUsdMo: number
}

/** Deterministic UUIDs (stable across resets). */
export const PREVIEW_PROJECT_IDS: Record<PreviewProjectKey, string> = {
  'customer-support-copilot': 'a1000001-0000-4000-8000-000000000001',
  'claims-intelligence': 'a1000001-0000-4000-8000-000000000002',
  'document-intelligence': 'a1000001-0000-4000-8000-000000000003',
  'fraud-detection-assistant': 'a1000001-0000-4000-8000-000000000004',
  'engineering-copilot': 'a1000001-0000-4000-8000-000000000005',
  'marketing-intelligence': 'a1000001-0000-4000-8000-000000000006',
  'supply-chain-assistant': 'a1000001-0000-4000-8000-000000000007',
  'enterprise-search': 'a1000001-0000-4000-8000-000000000008',
  'risk-analyst': 'a1000001-0000-4000-8000-000000000009',
  'finance-copilot': 'a1000001-0000-4000-8000-00000000000a',
}

export const PREVIEW_PROJECTS: PreviewProject[] = [
  {
    key: 'customer-support-copilot',
    id: PREVIEW_PROJECT_IDS['customer-support-copilot'],
    name: 'Customer Support Copilot',
    owner: 'Priya N.',
    team: 'Customer Operations',
    primaryModel: 'GPT-4.1',
    monthlyCostUsd: 38_240,
    requests: 1_120_000,
    inputTokensM: 420,
    outputTokensM: 88,
    budgetUsd: 40_000,
    latencyP95Ms: 840,
    errorRatePct: 0.4,
    cacheHitPct: 22,
    riskScore: 74,
    efficiencyScore: 61,
    trendPct: 4.2,
    optimizationUsdMo: 8_420,
  },
  {
    key: 'enterprise-search',
    id: PREVIEW_PROJECT_IDS['enterprise-search'],
    name: 'Enterprise Search',
    owner: 'Marcus T.',
    team: 'Platform',
    primaryModel: 'GPT-4.1-mini',
    monthlyCostUsd: 22_180,
    requests: 890_000,
    inputTokensM: 310,
    outputTokensM: 42,
    budgetUsd: 28_000,
    latencyP95Ms: 620,
    errorRatePct: 0.2,
    cacheHitPct: 38,
    riskScore: 58,
    efficiencyScore: 70,
    trendPct: -1.1,
    optimizationUsdMo: 5_180,
  },
  {
    key: 'document-intelligence',
    id: PREVIEW_PROJECT_IDS['document-intelligence'],
    name: 'Document Intelligence',
    owner: 'Elena R.',
    team: 'Platform',
    primaryModel: 'Claude Sonnet',
    monthlyCostUsd: 19_860,
    requests: 520_000,
    inputTokensM: 280,
    outputTokensM: 36,
    budgetUsd: 22_000,
    latencyP95Ms: 910,
    errorRatePct: 0.6,
    cacheHitPct: 18,
    riskScore: 62,
    efficiencyScore: 64,
    trendPct: 2.8,
    optimizationUsdMo: 4_720,
  },
  {
    key: 'engineering-copilot',
    id: PREVIEW_PROJECT_IDS['engineering-copilot'],
    name: 'Engineering Copilot',
    owner: 'Jordan K.',
    team: 'Engineering',
    primaryModel: 'GPT-4.1',
    monthlyCostUsd: 17_420,
    requests: 410_000,
    inputTokensM: 195,
    outputTokensM: 48,
    budgetUsd: 20_000,
    latencyP95Ms: 780,
    errorRatePct: 0.3,
    cacheHitPct: 28,
    riskScore: 55,
    efficiencyScore: 72,
    trendPct: 6.4,
    optimizationUsdMo: 3_960,
  },
  {
    key: 'claims-intelligence',
    id: PREVIEW_PROJECT_IDS['claims-intelligence'],
    name: 'Claims Intelligence',
    owner: 'Sofia L.',
    team: 'Customer Operations',
    primaryModel: 'Gemini',
    monthlyCostUsd: 14_600,
    requests: 280_000,
    inputTokensM: 160,
    outputTokensM: 22,
    budgetUsd: 18_000,
    latencyP95Ms: 690,
    errorRatePct: 0.5,
    cacheHitPct: 31,
    riskScore: 48,
    efficiencyScore: 76,
    trendPct: -2.4,
    optimizationUsdMo: 840,
  },
  {
    key: 'fraud-detection-assistant',
    id: PREVIEW_PROJECT_IDS['fraud-detection-assistant'],
    name: 'Fraud Detection Assistant',
    owner: 'Alex M.',
    team: 'Risk',
    primaryModel: 'GPT-4.1-mini',
    monthlyCostUsd: 12_400,
    requests: 190_000,
    inputTokensM: 88,
    outputTokensM: 14,
    budgetUsd: 15_000,
    latencyP95Ms: 540,
    errorRatePct: 0.15,
    cacheHitPct: 44,
    riskScore: 66,
    efficiencyScore: 81,
    trendPct: 1.2,
    optimizationUsdMo: 620,
  },
  {
    key: 'marketing-intelligence',
    id: PREVIEW_PROJECT_IDS['marketing-intelligence'],
    name: 'Marketing Intelligence',
    owner: 'Nina P.',
    team: 'Marketing',
    primaryModel: 'GPT-4.1-mini',
    monthlyCostUsd: 9_840,
    requests: 340_000,
    inputTokensM: 120,
    outputTokensM: 28,
    budgetUsd: 12_000,
    latencyP95Ms: 710,
    errorRatePct: 0.35,
    cacheHitPct: 26,
    riskScore: 42,
    efficiencyScore: 68,
    trendPct: 3.1,
    optimizationUsdMo: 2_400,
  },
  {
    key: 'supply-chain-assistant',
    id: PREVIEW_PROJECT_IDS['supply-chain-assistant'],
    name: 'Supply Chain Assistant',
    owner: 'David W.',
    team: 'Platform',
    primaryModel: 'text-embedding-3-large',
    monthlyCostUsd: 5_280,
    requests: 620_000,
    inputTokensM: 95,
    outputTokensM: 4,
    budgetUsd: 8_000,
    latencyP95Ms: 320,
    errorRatePct: 0.08,
    cacheHitPct: 52,
    riskScore: 35,
    efficiencyScore: 85,
    trendPct: -0.6,
    optimizationUsdMo: 140,
  },
  {
    key: 'risk-analyst',
    id: PREVIEW_PROJECT_IDS['risk-analyst'],
    name: 'Risk Analyst',
    owner: 'Olivia H.',
    team: 'Risk',
    primaryModel: 'Claude Sonnet',
    monthlyCostUsd: 4_920,
    requests: 95_000,
    inputTokensM: 72,
    outputTokensM: 18,
    budgetUsd: 8_500,
    latencyP95Ms: 880,
    errorRatePct: 0.22,
    cacheHitPct: 19,
    riskScore: 71,
    efficiencyScore: 63,
    trendPct: 5.8,
    optimizationUsdMo: 300,
  },
  {
    key: 'finance-copilot',
    id: PREVIEW_PROJECT_IDS['finance-copilot'],
    name: 'Finance Copilot',
    owner: 'Chris B.',
    team: 'Marketing',
    primaryModel: 'GPT-4.1',
    monthlyCostUsd: 3_680,
    requests: 85_000,
    inputTokensM: 48,
    outputTokensM: 12,
    budgetUsd: 6_000,
    latencyP95Ms: 760,
    errorRatePct: 0.18,
    cacheHitPct: 33,
    riskScore: 39,
    efficiencyScore: 74,
    trendPct: -1.8,
    optimizationUsdMo: 100,
  },
]

export const PREVIEW_TEAMS = [
  { team: 'Platform', spendUsd: 38_200, sharePct: 25.7 },
  { team: 'Customer Operations', spendUsd: 36_400, sharePct: 24.5 },
  { team: 'Engineering', spendUsd: 29_800, sharePct: 20.1 },
  { team: 'Risk', spendUsd: 22_600, sharePct: 15.2 },
  { team: 'Marketing', spendUsd: 10_420, sharePct: 7.0 },
  { team: 'Finance', spendUsd: 6_500, sharePct: 4.4 },
  { team: 'Supply Chain', spendUsd: 4_500, sharePct: 3.1 },
]
