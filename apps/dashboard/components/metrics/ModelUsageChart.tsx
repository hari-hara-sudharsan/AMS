'use client'

import { useId, useMemo, useState } from 'react'
import {
  ComposedChart, Area, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from 'recharts'
import { fmt, fmtTokens, fmtUsd3 } from '@/lib/format'
import { tierForModel } from '@/lib/model-tiers'

interface ModelUsagePoint { ts: string; cost: number; tokens: number; calls: number; latencyP95: number }
interface ModelUsageModel { model: string; cost: number; tokens: number; calls: number; latencyP95: number; series: ModelUsagePoint[] }
export interface ModelUsageResponse {
  granularity: string
  buckets: string[]
  models: ModelUsageModel[]
  totals: { cost: number; tokens: number; calls?: number; latencyP95?: number }
  project?: string
  window?: string
}

type Mode = 'sum' | 'ratio' | 'p95'
type Unit = 'cost' | 'tokens' | 'count' | 'ms'
type Tab = 'cost-model' | 'usage-model' | 'calls-model' | 'avgcost-model' | 'latency-model' | 'cost-tier'
interface MetricDef { key: Tab; label: string; field?: 'cost' | 'tokens' | 'calls'; mode: Mode; unit: Unit; groupByTier?: boolean }
// Six lenses on the same Langfuse-sourced data: spend, consumption, traffic,
// unit-economics (avg $/call), tail-risk (p95 latency), and tier portfolio.
const TABS: MetricDef[] = [
  { key: 'cost-model', label: 'Cost by model', field: 'cost', mode: 'sum', unit: 'cost' },
  { key: 'usage-model', label: 'Usage by model', field: 'tokens', mode: 'sum', unit: 'tokens' },
  { key: 'calls-model', label: 'Calls by model', field: 'calls', mode: 'sum', unit: 'count' },
  { key: 'avgcost-model', label: 'Avg $/call', mode: 'ratio', unit: 'cost' },
  { key: 'latency-model', label: 'p95 latency', mode: 'p95', unit: 'ms' },
  { key: 'cost-tier', label: 'Cost by tier', field: 'cost', mode: 'sum', unit: 'cost', groupByTier: true },
]

const PALETTE = ['#6366f1', '#06b6d4', '#f97316', '#a855f7', '#22c55e', '#ef4444', '#eab308', '#0ea5e9']
const OTHER_COLOR = '#94a3b8'
const TIER_COLOR: Record<string, string> = { frontier: '#f97316', mid: '#3b82f6', oss: '#22c55e' }
// Show only the top models by cost as their own series/chips; everything else
// rolls into a single "Other" bucket so the legend stays readable when there
// are dozens of models.
const TOP_N = 6

// 2-decimal money for the headline/chips; keep extra precision only for
// sub-cent values so tiny real spend never collapses to "$0.00" (trailing
// zeros trimmed: 0.009 → "$0.009", not "$0.00900").
const fmtCostSmall = (v: number) => (v > 0 && v < 0.01 ? `$${parseFloat(v.toFixed(5))}` : fmt(v, 2))
const fmtCount = (v: number) => Math.round(v).toLocaleString()
const fmtMs = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)}s` : `${Math.round(v)}ms`)
function unitFmt(unit: Unit): (v: number) => string {
  if (unit === 'cost') return fmtCostSmall
  if (unit === 'tokens') return fmtTokens
  if (unit === 'count') return fmtCount
  return fmtMs
}

// Compact axis-tick formatter: "$0.30" / "$12" / "$1.2K" for money, "251K" for
// tokens/calls — keeps the Y gutter narrow without losing meaning.
function axisFmt(unit: Unit): (v: number) => string {
  if (unit === 'cost') {
    return (v: number) => {
      if (v === 0) return '$0'
      const abs = Math.abs(v)
      if (abs >= 1_000_000) return `$${(v / 1_000_000).toFixed(1).replace(/\.0$/, '')}M`
      if (abs >= 1_000) return `$${(v / 1_000).toFixed(1).replace(/\.0$/, '')}K`
      if (abs >= 10) return `$${Math.round(v)}`
      if (abs >= 1) return `$${Number(v.toFixed(1))}`
      if (abs >= 0.01) return `$${v.toFixed(2)}`
      return `$${Number(v.toPrecision(1))}`
    }
  }
  if (unit === 'tokens' || unit === 'count') {
    return (v: number) => (v === 0 ? '0' : fmtTokens(Math.round(v)))
  }
  return fmtMs
}

// Clean white tooltip card: date header + per-series rows (color dot · name ·
// value), sorted by value so the biggest spender reads first.
// recharts v3 reads active/payload/label from context and omits them from the
// public TooltipProps type, so type the injected fields locally instead.
interface ChartTooltipEntry {
  value?: number | string
  name?: string | number
  dataKey?: string | number
  color?: string
  type?: string
}
interface ChartTooltipProps {
  active?: boolean
  payload?: ChartTooltipEntry[]
  label?: string | number
  fmtVal: (v: number) => string
}
function ChartTooltip({
  active, payload, label, fmtVal,
}: ChartTooltipProps) {
  if (!active || !payload || payload.length === 0) return null
  // Custom tooltip content receives ALL series — recharts only honors
  // tooltipType="none" in its default content, so drop the gradient Areas
  // (payload entry `type` is 'none') or every model would show twice.
  const rows = [...payload]
    .filter(p => p.value != null && p.type !== 'none')
    .sort((a, b) => Number(b.value) - Number(a.value))
  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-md px-3 py-2 min-w-[150px]">
      <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wide mb-1.5">{String(label)}</p>
      <div className="space-y-1">
        {rows.map(p => (
          <div key={String(p.dataKey)} className="flex items-center gap-1.5 text-[11px]">
            <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: p.color }} />
            <span className="text-slate-600 truncate max-w-[130px]">{p.name}</span>
            <span className="ml-auto pl-3 font-semibold text-slate-900 tabular-nums">{fmtVal(Number(p.value))}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

// Compact display name: drop the provider prefix ("azure/gpt-5.6-terra" → "gpt-5.6-terra")
// and a trailing "-preview" so long IDs don't wrap. Full name shown on hover.
function shortModelName(model: string): string {
  if (model === 'Other' || model === 'unknown') return model
  const base = model.includes('/') ? model.slice(model.lastIndexOf('/') + 1) : model
  return base.replace(/-preview(?:-\d.*)?$/i, '')
}

export function ModelUsageChart({ data, isLoading }: { data: ModelUsageResponse | null; isLoading: boolean }) {
  const [tab, setTab] = useState<Tab>('cost-model')
  const [hidden, setHidden] = useState<Set<string>>(() => new Set())
  // DOM-safe unique prefix for the per-series gradient defs (model keys can
  // contain '/' and '.', which are not valid in SVG ids).
  const gradPrefix = `mu${useId().replace(/[^a-zA-Z0-9]/g, '')}`

  const def = TABS.find(t => t.key === tab)!
  const { mode, unit, groupByTier } = def
  const fmtVal = unitFmt(unit)
  const fmtAxis = axisFmt(unit)
  const headlineLabel =
    mode === 'ratio' ? 'Avg $/call'
      : mode === 'p95' ? 'p95 latency'
        : unit === 'tokens' ? 'Tokens'
          : unit === 'count' ? 'Calls'
            : 'Cost'

  // Per-model magnitude used for Top-N selection + chip value, matching the
  // active metric (additive sum, ratio, or non-additive p95).
  const magnitude = (m: ModelUsageModel): number => {
    if (mode === 'p95') return m.latencyP95 ?? 0
    if (mode === 'ratio') return m.calls > 0 ? m.cost / m.calls : 0
    if (def.field === 'tokens') return m.tokens
    if (def.field === 'calls') return m.calls
    return m.cost
  }

  // Build the series list (key, label, color, total) + per-bucket chart rows.
  const { series, chartData } = useMemo(() => {
    if (!data || data.models.length === 0) return { series: [], chartData: [] as Record<string, number | string>[] }
    const buckets = data.buckets

    // Each group tracks additive components (cost/tokens/calls) plus a p95 max,
    // both overall and per-bucket, so any metric can be derived without re-querying.
    interface Acc { cost: number; tokens: number; calls: number; p95: number; byTs: Map<string, { cost: number; tokens: number; calls: number; p95: number }>; color?: string }
    const groups = new Map<string, Acc>()
    const ensure = (key: string, color?: string) => {
      let g = groups.get(key)
      if (!g) { g = { cost: 0, tokens: 0, calls: 0, p95: 0, byTs: new Map(), color }; groups.set(key, g) }
      return g
    }
    const addModel = (m: ModelUsageModel, key: string, color?: string) => {
      const g = ensure(key, color)
      g.cost += m.cost; g.tokens += m.tokens; g.calls += m.calls
      g.p95 = Math.max(g.p95, m.latencyP95 ?? 0)
      for (const p of m.series) {
        const b = g.byTs.get(p.ts) ?? { cost: 0, tokens: 0, calls: 0, p95: 0 }
        b.cost += p.cost; b.tokens += p.tokens; b.calls += p.calls
        b.p95 = Math.max(b.p95, p.latencyP95 ?? 0)
        g.byTs.set(p.ts, b)
      }
    }

    if (groupByTier) {
      for (const m of data.models) addModel(m, tierForModel(m.model), TIER_COLOR[tierForModel(m.model)])
    } else {
      const sorted = [...data.models].sort((a, b) => magnitude(b) - magnitude(a))
      sorted.forEach((m, i) => {
        const top = i < TOP_N
        addModel(m, top ? m.model : 'Other', top ? PALETTE[i % PALETTE.length] : OTHER_COLOR)
      })
    }

    // Derive the displayed value for a (cost,tokens,calls,p95) component bundle.
    const display = (c: { cost: number; tokens: number; calls: number; p95: number }): number => {
      if (mode === 'p95') return c.p95
      if (mode === 'ratio') return c.calls > 0 ? c.cost / c.calls : 0
      if (def.field === 'tokens') return c.tokens
      if (def.field === 'calls') return c.calls
      return c.cost
    }

    const series = [...groups.entries()]
      .map(([key, g]) => ({
        key,
        label: groupByTier ? key : shortModelName(key),
        full: key,
        color: g.color ?? OTHER_COLOR,
        total: display(g),
        byTs: g.byTs,
      }))
      .sort((a, b) => b.total - a.total)

    const chartData = buckets.map(ts => {
      const row: Record<string, number | string> = { ts }
      for (const [key, g] of groups) {
        const c = g.byTs.get(ts)
        row[key] = c ? display(c) : 0
      }
      return row
    })
    return { series, chartData }
  }, [data, tab]) // eslint-disable-line react-hooks/exhaustive-deps

  const visible = series.filter(s => !hidden.has(s.key))

  // Headline total is mode-aware: additive metrics sum; avg $/call is a weighted
  // ratio over visible models; p95 latency shows the worst visible tail (p95 is
  // not decomposable, so summing/averaging would be misleading).
  const headline = (): number => {
    if (visible.length === 0) return 0
    if (mode === 'sum') return visible.reduce((s, x) => s + x.total, 0)
    if (mode === 'p95') return Math.max(...visible.map(x => x.total))
    // ratio (avg $/call): weighted over models whose series (own or rolled-up
    // "Other") is currently visible.
    const allKeys = new Set(series.map(s => s.key))
    const visKeys = new Set(visible.map(v => v.key))
    const otherVisible = visKeys.has('Other')
    let cost = 0, calls = 0
    for (const m of data?.models ?? []) {
      const shown = allKeys.has(m.model) ? visKeys.has(m.model) : otherVisible
      if (shown) { cost += m.cost; calls += m.calls }
    }
    return calls > 0 ? cost / calls : 0
  }
  const total = headline()
  // When every series is visible, use the backend's canonical aggregate rather
  // than re-summing individually rounded model rows. This keeps the chart's
  // spend headline identical to the Overview Total Spend KPI.
  const isFullyVisible = visible.length === series.length
  const canonicalTotal = mode === 'sum' && isFullyVisible
    ? (def.field === 'cost' ? data?.totals.cost
      : def.field === 'tokens' ? data?.totals.tokens
        : def.field === 'calls' ? data?.totals.calls
          : undefined)
    : undefined
  const displayedTotal = canonicalTotal ?? total
  const headlineFormatter = unit === 'cost' && mode === 'sum' && isFullyVisible
    ? fmtUsd3
    : fmtVal

  const toggle = (key: string) =>
    setHidden(prev => { const n = new Set(prev); if (n.has(key)) { n.delete(key); } else { n.add(key); } return n })

  return (
    <div className="rounded-2xl border border-graphite-200/80 bg-white/90 shadow-ams-sm p-4 h-full flex flex-col">
      <div className="flex items-center justify-between gap-2 mb-3">
        <h2 className="text-title-sm text-graphite-950">Model usage</h2>
        <div className="relative flex-shrink-0">
          <select
            value={tab}
            onChange={e => setTab(e.target.value as Tab)}
            aria-label="Model usage metric"
            style={{ WebkitAppearance: 'none', MozAppearance: 'none', appearance: 'none', backgroundImage: 'none' }}
            className="appearance-none text-xs font-medium border border-graphite-200 rounded-xl pl-2.5 pr-7 py-1.5 bg-white text-graphite-600 hover:border-graphite-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/35 transition-colors duration-200 cursor-pointer"
          >
            {TABS.map(t => (
              <option key={t.key} value={t.key}>{t.label}</option>
            ))}
          </select>
          <svg viewBox="0 0 8 5" className="absolute right-2.5 top-1/2 -translate-y-1/2 w-2 h-1.5 text-slate-400 pointer-events-none" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M1 1l3 3 3-3" />
          </svg>
        </div>
      </div>

      {isLoading ? (
        <div className="flex flex-col flex-1">
          <div className="animate-pulse h-8 w-28 bg-slate-100 rounded mb-2" />
          <div className="animate-pulse h-4 w-3/4 bg-slate-50 rounded mb-3" />
          <div className="flex-1 min-h-[180px] animate-pulse bg-slate-50 rounded" />
        </div>
      ) : visible.length === 0 ? (
        <p className="flex-1 flex items-center justify-center text-xs text-slate-400 text-center">No model usage for this window</p>
      ) : (
        <>
          {/* Total headline */}
          <div className="mb-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900 tabular-nums">{headlineFormatter(displayedTotal)}</span>
            <span className="text-xs text-slate-400">{headlineLabel}</span>
          </div>

          {/* Legend chips (click to toggle) */}
          <div className="flex flex-wrap gap-x-3.5 gap-y-1 mb-3">
            {series.map(s => (
              <button
                key={s.key}
                onClick={() => toggle(s.key)}
                className={`inline-flex items-center gap-1.5 text-[11px] rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300/70 transition-opacity duration-150 ${hidden.has(s.key) ? 'opacity-40 line-through' : ''}`}
                title={`${s.full} — click to toggle`}
              >
                <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: s.color }} />
                <span className="text-slate-600 font-medium truncate max-w-[120px]">{s.label}</span>
                <span className="text-slate-400 tabular-nums">{fmtVal(s.total)}</span>
              </button>
            ))}
          </div>

          <div className="flex-1 min-h-[180px]">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={chartData} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                <defs>
                  {visible.map((s, i) => (
                    <linearGradient key={s.key} id={`${gradPrefix}-${i}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor={s.color} stopOpacity={0.08} />
                      <stop offset="100%" stopColor={s.color} stopOpacity={0} />
                    </linearGradient>
                  ))}
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" vertical={false} />
                <XAxis dataKey="ts" tickFormatter={(d: string) => d.slice(5)} tick={{ fontSize: 10, fill: '#94a3b8' }} tickLine={false} axisLine={false} dy={4} />
                <YAxis
                  width={44}
                  tickFormatter={fmtAxis}
                  tick={{ fontSize: 10, fill: '#94a3b8' }} tickLine={false} axisLine={false}
                />
                <Tooltip
                  content={<ChartTooltip fmtVal={fmtVal} />}
                  cursor={{ stroke: '#cbd5e1', strokeWidth: 1, strokeDasharray: '3 3' }}
                />
                {/* Soft gradient wash under each line (excluded from the tooltip
                    so each series reports once, via its Line). */}
                {visible.map((s, i) => (
                  <Area key={`a-${s.key}`} type="monotone" dataKey={s.key} name={s.label}
                    stroke="none" fill={`url(#${gradPrefix}-${i})`} fillOpacity={1}
                    activeDot={false} tooltipType="none" legendType="none" isAnimationActive={false} />
                ))}
                {visible.map(s => (
                  <Line key={s.key} type="monotone" dataKey={s.key} name={s.label}
                    stroke={s.color} strokeWidth={2}
                    dot={{ r: 2.5, fill: s.color, strokeWidth: 0 }}
                    activeDot={{ r: 4, fill: s.color, stroke: '#ffffff', strokeWidth: 1.5 }}
                    isAnimationActive={false} />
                ))}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </>
      )}
    </div>
  )
}
