'use client'

import { useEffect, useState } from 'react'
import { ListChecks } from 'lucide-react'
import { api } from '@/lib/api'
import type { PerTraceScore } from '@/lib/types'
import { EvalEvidenceModal } from './EvalEvidenceModal'

interface Props {
  itemId: string
  kind: string
  feature: string
  projectId?: string
  /** Per-trace scores already present on the action item payload
   * (`_eval_trace_scores`). When provided, the button renders instantly with no
   * network round-trip; the fetch below is skipped. */
  initialPerTraceScores?: PerTraceScore[]
  initialEvalScore?: number | null
  initialEvalScoreAt?: string | null
  initialThreshold?: number
  initialLangfuseHost?: string
}

/**
 * Standalone "View evaluated testcases" affordance for action items whose eval
 * gate has ALREADY passed (background-verified `open` items, or `applied` items).
 * These skip the EvalGatePanel entirely, so this fetches the persisted per-trace
 * scores directly and self-hides when there is nothing to show. For evals run
 * before per-testcase artifacts were captured, entries carry only {trace_id,
 * score}; the modal degrades gracefully.
 */
export function EvalEvidenceButton({
  itemId, kind, feature, projectId,
  initialPerTraceScores, initialEvalScore = null, initialEvalScoreAt = null,
  initialThreshold = 0.7, initialLangfuseHost,
}: Props) {
  const [perTraceScores, setPerTraceScores] = useState<PerTraceScore[]>(initialPerTraceScores ?? [])
  const [threshold, setThreshold] = useState(initialThreshold)
  const [evalScore, setEvalScore] = useState<number | null>(initialEvalScore)
  const [evalScoreAt, setEvalScoreAt] = useState<string | null>(initialEvalScoreAt)
  const [langfuseHost, setLangfuseHost] = useState<string | undefined>(initialLangfuseHost)
  const [open, setOpen] = useState(false)

  const hasInitialScores = !!(initialPerTraceScores && initialPerTraceScores.length > 0)

  useEffect(() => {
    let cancelled = false
    api.actionItems.evalScore(itemId, projectId).then((data) => {
      if (cancelled) return
      // Always adopt the live threshold — it's an env-configured value (AEP_EVAL_THRESHOLD),
      // not persisted on the item payload, so the initial 0.7 default would otherwise
      // never correct itself when the payload already carries per-trace scores below.
      if (typeof data.threshold === 'number') setThreshold(data.threshold)
      if (hasInitialScores) return // payload already carried the scores — skip re-fetching those
      setEvalScore(data.eval_score)
      if (data.per_trace_scores?.length) setPerTraceScores(data.per_trace_scores)
      if (data.eval_score_at) setEvalScoreAt(data.eval_score_at)
      if (data.langfuse_host) setLangfuseHost(data.langfuse_host)
    }).catch(() => { /* keep initial props on error */ })
    return () => { cancelled = true }
  }, [itemId, projectId, hasInitialScores])

  if (perTraceScores.length === 0) return null

  return (
    <>
      <button
        onClick={() => setOpen(true)}
        className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition-colors"
      >
        <ListChecks className="h-3.5 w-3.5" />
        View {perTraceScores.length} evaluated testcase{perTraceScores.length === 1 ? '' : 's'}
      </button>
      <EvalEvidenceModal
        open={open}
        onClose={() => setOpen(false)}
        feature={feature}
        kind={kind}
        perTraceScores={perTraceScores}
        threshold={threshold}
        evalScore={evalScore}
        evalScoreAt={evalScoreAt}
        langfuseHost={langfuseHost}
      />
    </>
  )
}
