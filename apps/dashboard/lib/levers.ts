'use client'
// Shared LEVERS definition used by both /optimize and /overview.
import { Database, GitBranch, Scissors, Package, Sparkles, Network, type LucideIcon } from 'lucide-react'

export interface LeverDef {
  key: string
  label: string
  description: string
  validateGate: string
  kinds: string[]
  Icon: LucideIcon
}

export const LEVERS: LeverDef[] = [
  {
    key: 'cache',
    label: 'Semantic Caching',
    description: 'Cache AI responses for equivalent queries — eliminate the model call entirely',
    validateGate: 'each optimization must achieve >= 20% cost reduction AND <3-5% quality drop before shipping. Run A/B experiment first — see Experiment Tracker in Governance.',
    kinds: ['enable_cache', 'cache_drift'],
    Icon: Database,
  },
  {
    key: 'routing',
    label: 'LLM Routing & Model Tiering',
    description: 'Route calls to the optimal model tier based on query complexity',
    validateGate: 'routing changes require eval score >= 0.85 on shadow traffic before promotion.',
    kinds: ['model_downgrade'],
    Icon: GitBranch,
  },
  {
    key: 'compression',
    label: 'Prompt Compression',
    description: 'Reduce token count with LLMLingua-2 — cut input costs without quality loss',
    validateGate: 'compression must maintain ROUGE-L >= 0.90 vs. uncompressed baseline.',
    kinds: ['prompt_compress'],
    Icon: Scissors,
  },
  {
    key: 'batch',
    label: 'Batch Non-Urgent Workloads',
    description: 'Defer non-time-sensitive calls to async batch endpoints for lower-cost processing',
    validateGate: 'batch migration requires P95 latency SLA review and stakeholder sign-off.',
    kinds: ['batch_candidate'],
    Icon: Package,
  },
  {
    key: 'output-optimization',
    label: 'Output Optimization',
    description: 'Right-size reasoning effort and response format to cut wasted output tokens',
    validateGate: 'output-shape changes require eval score >= 0.7 before shipping — response format/effort change.',
    kinds: ['reasoning_effort_tuning', 'verbose_output_detection'],
    Icon: Sparkles,
  },
  {
    key: 'multi-agent-optimization',
    label: 'Multi-Agent Optimization',
    description: 'Trim duplicated and runaway context across sub-agent hops, spawns, and swarms',
    validateGate: 'context/orchestration changes require eval score >= 0.7 before shipping — sub-agent inputs change.',
    kinds: [
      'multi_agent_optimization',
      'multi_agent_context_optimization',
      'multi_agent_orchestration_optimization',
      'swarm_duplicate_work_detection',
    ],
    Icon: Network,
  },
]

// Returns the lever that owns the given action-item kind, or a generic fallback.
export function leverForKind(kind: string): LeverDef {
  return (
    LEVERS.find(l => l.kinds.includes(kind)) ?? {
      key: 'other',
      label: 'Optimization',
      description: 'Optimization opportunity identified by the rule engine.',
      validateGate: 'review before applying.',
      kinds: [kind],
      Icon: Package,
    }
  )
}
