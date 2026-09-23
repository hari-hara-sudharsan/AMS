'use client'

import { useState, useEffect, useCallback } from 'react'
import { RefreshCw, Shuffle } from 'lucide-react'
import { api } from '@/lib/api'
import type { TierAutoDistributionResponse, TierAutoTierItem } from '@/lib/types'

interface Props {
  /** Selected project, or '' for All Projects (aggregates across `projects`). */
  project: string
  /** Known project list — used to fan out when project is ''. */
  projects?: string[]
  /** ISO window bounds (from the page's time-window selector). */
  from: string
  to: string
  /** Precomputed overview snapshot value; avoids per-project Langfuse scans. */
  snapshotData?: TierAutoDistributionResponse | null
  /** Wait for overview-v2 before falling back to legacy per-project fetches. */
  snapshotLoading?: boolean
}

const TIER_STYLE: Record<string, { label: string; bar: string; chip: string }> = {
  'tier-high': { label: 'tier-high', bar: 'bg-violet-500',  chip: 'bg-violet-50 text-violet-700' },
  'tier-mid':  { label: 'tier-mid',  bar: 'bg-blue-500',    chip: 'bg-blue-50 text-blue-700' },
  'tier-low':  { label: 'tier-low',  bar: 'bg-emerald-500', chip: 'bg-emerald-50 text-emerald-700' },
  fallback:    { label: 'fallback (load-balanced)', bar: 'bg-slate-400', chip: 'bg-slate-100 text-slate-600' },
}
const TIER_ORDER: Record<string, number> = { 'tier-high': 0, 'tier-mid': 1, 'tier-low': 2, fallback: 3 }

// Stable default so an omitted `projects` prop never changes identity between
// renders (an inline `[]` default would re-trigger the load effect forever).
const NO_PROJECTS: string[] = []

/** Merge per-project responses into one aggregate (weighted-average scores). */
function mergeResponses(responses: TierAutoDistributionResponse[]): TierAutoDistributionResponse | null {
  if (responses.length === 0) return null
  const base = responses[0]
  const tierAcc = new Map<string, { count: number; scoreWeighted: number; scoredCount: number }>()
  let total = 0, routed = 0, fallback = 0, truncated = false
  let scoreWeighted = 0, scoredCalls = 0
  for (const r of responses) {
    total += r.total_tier_auto_calls
    routed += r.quality_routed_calls
    fallback += r.fallback_calls
    truncated = truncated || r.truncated
    if (r.avg_router_score !== null && r.quality_routed_calls > 0) {
      scoreWeighted += r.avg_router_score * r.quality_routed_calls
      scoredCalls += r.quality_routed_calls
    }
    for (const t of r.tiers) {
      const acc = tierAcc.get(t.tier) ?? { count: 0, scoreWeighted: 0, scoredCount: 0 }
      acc.count += t.call_count
      if (t.avg_router_score > 0) {
        acc.scoreWeighted += t.avg_router_score * t.call_count
        acc.scoredCount += t.call_count
      }
      tierAcc.set(t.tier, acc)
    }
  }
  const tiers: TierAutoTierItem[] = Array.from(tierAcc.entries())
    .sort((a, b) => (TIER_ORDER[a[0]] ?? 99) - (TIER_ORDER[b[0]] ?? 99))
    .map(([tier, acc]) => ({
      tier,
      call_count: acc.count,
      pct_calls: total > 0 ? (100 * acc.count) / total : 0,
      avg_router_score: acc.scoredCount > 0 ? acc.scoreWeighted / acc.scoredCount : 0,
    }))
  return {
    ...base,
    project: 'all',
    total_tier_auto_calls: total,
    quality_routed_calls: routed,
    fallback_calls: fallback,
    tiers,
    avg_router_score: scoredCalls > 0 ? scoreWeighted / scoredCalls : null,
    truncated,
  }
}

export default function TierAutoDistributionPanel({ project, projects = NO_PROJECTS, from, to, snapshotData, snapshotLoading = false }: Props) {
  const [data, setData] = useState<TierAutoDistributionResponse | null>(null)
  const [loading, setLoading] = useState(false)
  // Depend on array CONTENT, not identity — parents passing a fresh array each
  // render must not re-trigger the load effect.
  const projectsKey = projects.join(',')

  const load = useCallback(async () => {
    const targets = project ? [project] : projectsKey.split(',').filter(Boolean)
    if (targets.length === 0) return
    setLoading(true)
    try {
      const settled = await Promise.allSettled(
        targets.map(p => api.metrics.tierAutoDistribution({ project: p, from, to }))
      )
      const ok = settled
        .filter((r): r is PromiseFulfilledResult<TierAutoDistributionResponse> => r.status === 'fulfilled')
        .map(r => r.value)
        // Defensive: a proxy edge case can fulfil with null/malformed JSON — never merge those.
        .filter(r => r != null && typeof r.total_tier_auto_calls === 'number')
      // Fail-soft: if every project fetch failed (slow Langfuse scan, 504s,
      // service down), KEEP the last good data — a transient failure must not
      // wipe numbers already on screen. Zero state only when we never had data.
      if (ok.length > 0) {
        setData(project ? ok[0] : mergeResponses(ok))
      }
    } catch {
      /* keep last good data */
    } finally { setLoading(false) }
  }, [project, projectsKey, from, to])

  useEffect(() => {
    if (snapshotData) {
      setData(snapshotData)
      setLoading(false)
      return
    }
    // On initial mount the overview snapshot has not arrived yet. Waiting here
    // prevents a short null state from launching the old N-project fan-out.
    if (snapshotLoading) return
    load()
  }, [load, snapshotData, snapshotLoading])

  return (
    <div className="min-w-0 bg-white border border-slate-200 rounded-xl shadow-sm p-4">
      <div className="flex items-center justify-between mb-0.5">
        <div className="flex items-center gap-2">
          <Shuffle size={13} className="text-slate-400" />
          <h4 className="text-sm font-bold text-slate-900">tier-auto Routing</h4>
        </div>
        <button onClick={load} disabled={loading}
          className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-slate-600 disabled:opacity-40 transition-colors">
          <RefreshCw size={11} className={loading ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>
      <p className="text-xs text-slate-400 mb-3">Where quality-routed tier-auto calls landed</p>

      {(!data || data.total_tier_auto_calls === 0) && !loading && (
        <p className="text-xs text-slate-400 text-center py-4">
          No tier-auto traffic in this window — calls with model=&quot;tier-auto&quot; land here.
        </p>
      )}

      {data && data.total_tier_auto_calls > 0 && (
        <div className="space-y-4">
          {/* Summary strip */}
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-lg bg-slate-50 px-3 py-2">
              <p className="text-[11px] text-slate-400">tier-auto calls</p>
              <p className="text-sm font-semibold text-slate-800 tabular-nums">{data.total_tier_auto_calls}</p>
            </div>
            <div className="rounded-lg bg-slate-50 px-3 py-2">
              <p className="text-[11px] text-slate-400">Quality-routed</p>
              <p className="text-sm font-semibold text-slate-800 tabular-nums">
                {data.quality_routed_calls}
                <span className="ml-1 text-[11px] font-normal text-slate-400">
                  ({data.total_tier_auto_calls ? (100 * data.quality_routed_calls / data.total_tier_auto_calls).toFixed(0) : 0}%)
                </span>
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 px-3 py-2">
              <p className="text-[11px] text-slate-400">Avg complexity score</p>
              <p className="text-sm font-semibold text-slate-800 tabular-nums">
                {data.avg_router_score !== null ? data.avg_router_score.toFixed(2) : '—'}
              </p>
            </div>
          </div>

          {/* Per-tier bars */}
          <div className="space-y-2">
            {data.tiers.map(t => {
              const style = TIER_STYLE[t.tier] ?? TIER_STYLE.fallback
              return (
                <div key={t.tier} className="flex items-center gap-3">
                  <span className={`w-44 shrink-0 text-[11px] px-2 py-0.5 rounded-full font-mono font-medium ${style.chip}`}>
                    {style.label}
                  </span>
                  <div className="flex-1 h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div className={`h-full rounded-full ${style.bar}`} style={{ width: `${Math.max(t.pct_calls, 1)}%` }} />
                  </div>
                  <span className="w-24 text-right text-xs font-mono text-slate-600 tabular-nums">
                    {t.call_count} · {t.pct_calls.toFixed(1)}%
                  </span>
                </div>
              )
            })}
          </div>

          {data.fallback_calls > 0 && (
            <p className="text-[11px] text-slate-400">
              {data.fallback_calls} call{data.fallback_calls === 1 ? '' : 's'} fell back to load-balanced routing
              (classifier fail-open or explicit route_mode opt-out).
            </p>
          )}
          {data.truncated && (
            <p className="text-[11px] text-amber-600">Window truncated at the 1000-trace scan ceiling — counts are a lower bound.</p>
          )}
        </div>
      )}
    </div>
  )
}
