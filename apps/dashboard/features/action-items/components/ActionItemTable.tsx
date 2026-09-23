'use client'
import { useState, useEffect, useCallback, useMemo } from 'react'
import { useRouter } from 'next/navigation'
import { CheckCircle2, Clock, RotateCcw } from 'lucide-react'
import { ApplyButton } from './ApplyButton'
import { ConfigPayload } from './ConfigPayload'
import { ConfirmDialog } from './ConfirmDialog'
import { ActionItemDrawer } from './ActionItemDrawer'
import { ActionItemHistory } from './ActionItemHistory'
import { ErrorCallout } from '@/components/shared/ErrorCallout'
import { api } from '@/lib/api'
import { effectiveSavingsYr } from '@/lib/savings'
import { KIND_DISPLAY, KIND_EFFORT, KIND_ICON } from '@/lib/format'
import type { ActionItemRow, ActionItemDetailResponse, SchedulerStatus } from '@/lib/types'

interface Props {
  items: ActionItemRow[]
  projectId?: string
  onRefresh: () => void
}

// Category tabs — mirrors LiveActionItems tabs
const TABS = [
  { id: 'routing',     label: 'LLM Routing',       kinds: ['model_downgrade', 'governance_gap', 'untagged_spend'] },
  { id: 'compression', label: 'Prompt Compression', kinds: ['prompt_compress'] },
  { id: 'cache',       label: 'Semantic Cache',     kinds: ['enable_cache', 'cache_drift'] },
  { id: 'batching',    label: 'Batching',           kinds: ['batch_candidate', 'runaway_risk'] },
  { id: 'output-optimization', label: 'Output Optimization', kinds: ['reasoning_effort_tuning', 'verbose_output_detection'] },
  { id: 'multi-agent-optimization', label: 'Multi-Agent Optimization', kinds: ['multi_agent_optimization', 'multi_agent_context_optimization', 'multi_agent_orchestration_optimization', 'swarm_duplicate_work_detection'] },
] as const
type TabId = (typeof TABS)[number]['id']

const EFFORT_STYLE: Record<string, string> = {
  low:    'border-emerald-200 bg-emerald-50 text-emerald-700',
  medium: 'border-amber-200 bg-amber-50 text-amber-700',
  high:   'border-rose-200 bg-rose-50 text-rose-700',
}

const RISK_STYLE: Record<string, string> = {
  none:          'border-emerald-200 bg-emerald-50 text-emerald-700',
  eval_required: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  high:          'border-rose-200 bg-rose-50 text-rose-700',
}

const RISK_LABEL: Record<string, string> = {
  none:          'no quality risk',
  eval_required: 'eval gate passed',
  high:          'high risk',
}

function fmtSavingsYr(v: number): string {
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1_000) return `$${Math.round(v / 1_000)}K`
  if (v >= 1) return `$${v.toFixed(2)}`
  if (v > 0) return `$${v.toFixed(4)}`
  return '—'
}

function fmtRelTime(iso: string | null): string {
  if (!iso) return '—'
  const ms = Date.now() - new Date(iso).getTime()
  const h = Math.floor(ms / 3600000)
  if (h < 1) return 'just now'
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function fmtFuture(iso: string | null): string {
  if (!iso) return '—'
  const ms = new Date(iso).getTime() - Date.now()
  if (ms <= 0) return 'soon'
  const h = Math.floor(ms / 3600000)
  if (h < 1) return 'in <1h'
  if (h < 24) return `in ${h}h`
  return `in ${Math.floor(h / 24)}d`
}

export function ActionItemTable({ items, projectId, onRefresh }: Props) {
  const router = useRouter()
  const initialHistoryItems = useMemo(() => items.filter(i => i.status !== 'open'), [items])
  const [tab, setTab] = useState<'open' | 'history'>('open')
  const [activeCategory, setActiveCategory] = useState<TabId>('routing')
  const [error, setError] = useState<string | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  const [pendingDismiss, setPendingDismiss] = useState<ActionItemRow | null>(null)
  const [pendingRevert, setPendingRevert] = useState<ActionItemRow | null>(null)
  const [inFlight, setInFlight] = useState<Record<string, boolean>>({})
  const [drawerItem, setDrawerItem] = useState<ActionItemDetailResponse | null>(null)
  const [historyItems, setHistoryItems] = useState<ActionItemRow[]>(initialHistoryItems)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [schedulerStatus, setSchedulerStatus] = useState<SchedulerStatus | null>(null)

  useEffect(() => {
    api.scheduler?.status?.().then(setSchedulerStatus).catch(() => null)
  }, [])

  useEffect(() => {
    if (tab !== 'history') return
    setHistoryLoading(true)
    api.actionItems.list(projectId, 'applied,dismissed,reverted')
      .then(r => setHistoryItems(r.items))
      .catch(() => setHistoryItems(initialHistoryItems))
      .finally(() => setHistoryLoading(false))
  }, [tab, projectId, initialHistoryItems])

  const setItemInFlight = (id: string, loading: boolean) =>
    setInFlight((prev) => ({ ...prev, [id]: loading }))

  const handleApply = useCallback(async (id: string, overrides?: { max_budget?: number }) => {
    setError(null)
    setWarning(null)
    setItemInFlight(id, true)
    try {
      const res = await api.actionItems.apply(id, projectId, overrides)
      // B7: the item is recorded as applied, but the live gateway push may not
      // have happened (managed gateway rejected/unreachable). Surface that warning
      // so an un-pushed optimization is never shown as silently live.
      if (res?.warn) setWarning(res.warn)
      onRefresh()
    } catch (e: unknown) {
      const err = e as { status?: number }
      if (err?.status === 422) { onRefresh() }
      else { setError('Apply failed. Check service logs.') }
    } finally {
      setItemInFlight(id, false)
    }
  }, [onRefresh, projectId])

  const handleDismissConfirm = async () => {
    if (!pendingDismiss) return
    const item = pendingDismiss
    setPendingDismiss(null)
    setItemInFlight(item.id, true)
    try { await api.actionItems.dismiss(item.id, projectId); onRefresh() }
    catch { setError('Dismiss failed.') }
    finally { setItemInFlight(item.id, false) }
  }

  const handleReopen = async (item: ActionItemRow) => {
    setItemInFlight(item.id, true)
    try { await api.actionItems.reopen(item.id, projectId); onRefresh() }
    catch { setError('Reopen failed — a newer item may already cover this scope.') }
    finally { setItemInFlight(item.id, false) }
  }

  const handleRevertConfirm = async () => {
    if (!pendingRevert) return
    const item = pendingRevert
    setPendingRevert(null)
    setItemInFlight(item.id, true)
    try { await api.actionItems.revert(item.id, projectId); onRefresh() }
    catch { setError('Revert failed.') }
    finally { setItemInFlight(item.id, false) }
  }

  const handleCardClick = async (item: ActionItemRow) => {
    if (item.kind === 'prompt_compress') {
      const project = item.project_id ?? ''
      const agent = String(item.scope?.feature ?? '')
      if (project && agent) {
        router.push(
          `/optimize/prompt-compression?project=${encodeURIComponent(project)}&agent=${encodeURIComponent(agent)}`,
        )
        return
      }
    }
    setDrawerItem({ ...item, rationale: null, required_score_name: null })
    try {
      const detail = await api.actionItems.get(item.id, projectId)
      setDrawerItem(detail)
    } catch { /* drawer already shown without rationale */ }
  }

  const openItems = items.filter(i => i.status === 'open')

  // Bucket open items into category tabs
  const itemsByTab: Record<TabId, ActionItemRow[]> = {
    routing: [], compression: [], cache: [], batching: [],
    'output-optimization': [], 'multi-agent-optimization': [],
  }
  for (const item of openItems) {
    const found = TABS.find(t => (t.kinds as readonly string[]).includes(item.kind))
    if (found) itemsByTab[found.id].push(item)
    else itemsByTab.routing.push(item)
  }
  // Sort each bucket by savings desc
  for (const bucket of Object.values(itemsByTab)) {
    bucket.sort((a, b) => (b.est_savings_usd_yr ?? 0) - (a.est_savings_usd_yr ?? 0))
  }

  const activeItems = itemsByTab[activeCategory]
  const firstPopulated = TABS.find(t => itemsByTab[t.id].length > 0)

  // ── Sub-components ─────────────────────────────────────────────────────────

  const ActionCard = ({ item }: { item: ActionItemRow }) => {
    const effort = KIND_EFFORT[item.kind] ?? 'medium'
    const icon = KIND_ICON[item.kind] ?? '•'
    const displayName = KIND_DISPLAY[item.kind] ?? item.kind
    const isApplied = item.status === 'applied'
    const scopeEntries = Object.entries(item.scope ?? {})

    return (
      <div
        className={[
          'w-full rounded-xl border px-4 py-3 transition-all duration-150',
          isApplied ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-white hover:border-slate-300 hover:shadow-sm',
        ].join(' ')}
      >
        {/* Top row: clickable area */}
        <button
          type="button"
          onClick={() => handleCardClick(item)}
          className="w-full text-left"
        >
          <div className="flex items-start gap-3">
            <span className="mt-0.5 shrink-0 text-base leading-none">{icon}</span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <p className="text-sm font-semibold text-slate-900">{displayName}</p>
                {isApplied && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700">
                    <CheckCircle2 size={9} /> applied
                  </span>
                )}
              </div>
              {scopeEntries.length > 0 && (
                <p className="mt-0.5 text-[11px] text-slate-400">
                  {scopeEntries.map(([k, v]) => `${k}: ${v}`).join(' · ')}
                </p>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className={`rounded-full border px-2 py-0.5 font-semibold capitalize ${EFFORT_STYLE[effort]}`}>
                  {effort} effort
                </span>
                {item.quality_risk !== 'none' && (
                  <span className={`rounded-full border px-2 py-0.5 font-semibold ${RISK_STYLE[item.quality_risk]}`}>
                    {RISK_LABEL[item.quality_risk] ?? item.quality_risk}
                  </span>
                )}
              </div>
            </div>
            {/* Savings */}
            <div className="shrink-0 text-right">
              {effectiveSavingsYr(item) > 0 ? (
                <>
                  <p className="text-sm font-bold text-slate-800">{fmtSavingsYr(effectiveSavingsYr(item))}</p>
                  <p className="text-[10px] text-slate-400">est. /yr</p>
                </>
              ) : (item.kind === 'untagged_spend' || item.kind === 'governance_gap') ? (
                <p className="text-[10px] text-slate-400">compliance</p>
              ) : null}
            </div>
          </div>
        </button>

        {/* Action buttons */}
        {item.status === 'open' && (
          <div className="mt-3 flex items-center gap-2 border-t border-slate-100 pt-3">
            <ApplyButton
              id={item.id}
              kind={item.kind}
              qualityRisk={item.quality_risk as 'none' | 'eval_required' | 'high'}
              onApply={handleApply}
            />
            <button
              type="button"
              disabled={!!inFlight[item.id]}
              onClick={() => setPendingDismiss(item)}
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
            >
              Dismiss
            </button>
          </div>
        )}
        {item.status === 'applied' && (
          <div className="mt-3 flex items-center gap-2 border-t border-slate-100 pt-3">
            <ConfigPayload payload={item.payload} />
            <button
              type="button"
              disabled={!!inFlight[item.id]}
              onClick={() => setPendingRevert(item)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 px-3 py-1.5 text-xs font-medium text-rose-600 transition-colors hover:bg-rose-50 disabled:opacity-50"
            >
              <RotateCcw size={11} /> Revert
            </button>
          </div>
        )}
      </div>
    )
  }

  const EmptyState = () => (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-10 text-center">
      <Clock size={18} className="text-slate-300" />
      <p className="text-sm font-medium text-slate-600">No open action items</p>
      {schedulerStatus ? (
        <p className="text-xs text-slate-400">
          {schedulerStatus.last_run_at ? `Last run: ${fmtRelTime(schedulerStatus.last_run_at)}` : 'No runs yet'}
          {schedulerStatus.next_run_at ? ` · Next run: ${fmtFuture(schedulerStatus.next_run_at)}` : ''}
          {schedulerStatus.last_item_count != null ? ` · Found ${schedulerStatus.last_item_count} items` : ''}
        </p>
      ) : (
        <p className="text-xs text-slate-400">Check back after the next scheduled run.</p>
      )}
    </div>
  )

  // ── Render ─────────────────────────────────────────────────────────────────

  return (
    <div>
      {error && <div className="mb-4"><ErrorCallout message={error} /></div>}

      {warning && (
        <div className="mb-4 flex items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800" role="alert">
          <span className="mt-0.5 shrink-0 text-base">⚠</span>
          <span>{warning}</span>
        </div>
      )}

      {/* Top-level open / history tabs */}
      <div className="mb-4 flex gap-1 rounded-lg bg-slate-100 p-1 w-fit">
        {(['open', 'history'] as const).map(t => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={`rounded-md px-4 py-1.5 text-sm font-medium transition-colors ${
              tab === t ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {t === 'open' ? `Open (${openItems.length})` : 'History'}
          </button>
        ))}
      </div>

      {tab === 'open' && (
        <>
          {openItems.length === 0 ? (
            <EmptyState />
          ) : (
            <>
              {/* Category tab bar */}
              <div className="mb-4 flex gap-0 overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-1">
                {TABS.map(t => {
                  const count = itemsByTab[t.id].length
                  const isActive = activeCategory === t.id
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setActiveCategory(t.id)}
                      className={[
                        'flex min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs font-semibold transition-all duration-150',
                        isActive ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700',
                      ].join(' ')}
                    >
                      <span className="truncate">{t.label}</span>
                      {count > 0 && (
                        <span className={[
                          'inline-flex h-4 min-w-[16px] items-center justify-center rounded-full px-1 text-[10px] font-bold leading-none',
                          isActive ? 'bg-slate-900 text-white' : 'bg-slate-200 text-slate-600',
                        ].join(' ')}>
                          {count}
                        </span>
                      )}
                    </button>
                  )
                })}
              </div>

              {/* Cards for active category */}
              {activeItems.length > 0 ? (
                <div className="space-y-2.5">
                  {activeItems.map(item => <ActionCard key={item.id} item={item} />)}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-6 text-center">
                  <p className="text-xs text-slate-400">
                    No {TABS.find(t => t.id === activeCategory)?.label} issues detected
                  </p>
                  {firstPopulated && firstPopulated.id !== activeCategory && (
                    <button
                      type="button"
                      onClick={() => setActiveCategory(firstPopulated.id)}
                      className="text-xs font-medium text-indigo-600 hover:underline"
                    >
                      See {itemsByTab[firstPopulated.id].length} item{itemsByTab[firstPopulated.id].length > 1 ? 's' : ''} in {firstPopulated.label}
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}

      {tab === 'history' && (
        historyLoading
          ? <div className="py-8 text-center text-sm text-slate-400">Loading history…</div>
          : <ActionItemHistory items={historyItems} onRevert={setPendingRevert} onReopen={handleReopen} inFlight={inFlight} />
      )}

      <ConfirmDialog
        isOpen={pendingDismiss != null}
        title="Dismiss action item?"
        message="Mark dismissed and remove from the open list. You can reopen it later from the History tab."
        confirmLabel="Dismiss Item"
        confirmColor="red"
        onConfirm={handleDismissConfirm}
        onClose={() => setPendingDismiss(null)}
      />
      <ConfirmDialog
        isOpen={pendingRevert != null}
        title="Revert change?"
        message="Revert this change? LiteLLM config will be restored and item returns to open."
        confirmLabel="Revert Change"
        confirmColor="red"
        onConfirm={handleRevertConfirm}
        onClose={() => setPendingRevert(null)}
      />

      <ActionItemDrawer
        item={drawerItem}
        projectId={projectId}
        onClose={() => setDrawerItem(null)}
        onRefresh={onRefresh}
      />
    </div>
  )
}
