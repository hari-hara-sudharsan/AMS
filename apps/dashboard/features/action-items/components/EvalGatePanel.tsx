'use client'

import { useEffect, useState, useCallback } from 'react'
import { Lock, PlayCircle, Loader2, CheckCircle, ExternalLink, ListChecks } from 'lucide-react'
import { api } from '@/lib/api'
import type { PerTraceScore } from '@/lib/types'
import { EvalEvidenceModal } from './EvalEvidenceModal'

interface Props {
  itemId: string
  scoreName: string
  projectId?: string
  onGatePassed: () => void
  /** Action item kind + feature — used to label the evaluation-details report. */
  kind?: string
  feature?: string
  /** Per-trace scores already present on the action item payload
   * (`_eval_trace_scores`). When provided, the panel seeds the evidence button
   * instantly with no network round-trip. */
  initialPerTraceScores?: PerTraceScore[]
  initialEvalScore?: number | null
  initialEvalScoreAt?: string | null
}

type PanelState = 'checking' | 'locked' | 'running' | 'passed' | 'error'

export function EvalGatePanel({
  itemId, scoreName, projectId, onGatePassed, kind = '', feature = '',
  initialPerTraceScores, initialEvalScore = null, initialEvalScoreAt = null,
}: Props) {
  const hasInitialScores = !!(initialPerTraceScores && initialPerTraceScores.length > 0)
  const [state, setState] = useState<PanelState>(hasInitialScores ? 'locked' : 'checking')
  const [evalScore, setEvalScore] = useState<number | null>(initialEvalScore)
  const [threshold, setThreshold] = useState(0.7)
  const [runResult, setRunResult] = useState<{ traces_sampled: number; scores_submitted: number; mean_score: number } | null>(null)
  const [perTraceScores, setPerTraceScores] = useState<PerTraceScore[]>(initialPerTraceScores ?? [])
  const [evalScoreAt, setEvalScoreAt] = useState<string | null>(initialEvalScoreAt)
  const [langfuseHost, setLangfuseHost] = useState<string | undefined>(undefined)
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const checkScore = useCallback(async () => {
    try {
      const data = await api.actionItems.evalScore(itemId, projectId)
      if (typeof data.threshold === 'number') setThreshold(data.threshold)
      setEvalScore(data.eval_score)
      if (data.per_trace_scores?.length) setPerTraceScores(data.per_trace_scores)
      if (data.eval_score_at) setEvalScoreAt(data.eval_score_at)
      if (data.langfuse_host) setLangfuseHost(data.langfuse_host)
      if (data.eval_score !== null && data.threshold !== null && data.eval_score >= data.threshold) {
        setState('passed')
        onGatePassed()
      } else {
        // Don't override 'running' — a trigger-eval may be in-flight
        setState(prev => prev === 'running' ? 'running' : 'locked')
      }
    } catch {
      setState(prev => prev === 'running' ? 'running' : 'locked')
    }
  }, [itemId, projectId, onGatePassed])

  // Initial check + 10s poll while locked
  useEffect(() => {
    checkScore()
  }, [checkScore])

  useEffect(() => {
    if (state !== 'locked') return
    const interval = setInterval(checkScore, 10_000)
    return () => clearInterval(interval)
  }, [state, checkScore])

  const handleRunEval = async () => {
    setState('running')
    setErrorMsg(null)
    try {
      const result = await api.actionItems.triggerEval(itemId, projectId)
      setRunResult(result)
      setEvalScore(result.mean_score)
      if (typeof result.threshold === 'number') setThreshold(result.threshold)
      if (result.per_trace_scores?.length) setPerTraceScores(result.per_trace_scores)
      if (result.langfuse_host) setLangfuseHost(result.langfuse_host)
      if (result.gate_passed) {
        setState('passed')
        onGatePassed()
      } else {
        setState('locked')
      }
    } catch (e: unknown) {
      const err = e as { body?: { detail?: string } }
      setErrorMsg(err?.body?.detail ?? 'Eval run failed — check service logs.')
      setState('error')
    }
  }

  // Without a configured Langfuse UI, fall back to the dashboard's own /scores
  // page (the old localhost:3000 default pointed back at the dashboard and 404'd).
  const langfuseUrl = process.env.NEXT_PUBLIC_LANGFUSE_URL?.replace(/\/$/, '')
  const scoresPageUrl = langfuseUrl ? `${langfuseUrl}/scores` : '/scores'

  if (state === 'checking') {
    return (
      <div className="flex items-center gap-2 rounded-lg px-4 py-2.5 bg-slate-50 border border-slate-200 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" />
        Checking eval gate…
      </div>
    )
  }

  const detailsButton = perTraceScores.length > 0 && (
    <button
      onClick={() => setEvidenceOpen(true)}
      className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition-colors"
    >
      <ListChecks className="h-3.5 w-3.5" />
      View {perTraceScores.length} evaluated testcase{perTraceScores.length === 1 ? '' : 's'}
    </button>
  )

  const evidenceModal = (
    <EvalEvidenceModal
      open={evidenceOpen}
      onClose={() => setEvidenceOpen(false)}
      feature={feature || scoreName}
      kind={kind}
      perTraceScores={perTraceScores}
      threshold={threshold}
      evalScore={evalScore}
      evalScoreAt={evalScoreAt}
      langfuseHost={langfuseHost}
    />
  )

  if (state === 'passed') {
    return (
      <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-4 py-3 space-y-2.5">
        <div className="flex items-center gap-2 text-sm text-emerald-700">
          <CheckCircle className="h-4 w-4 shrink-0" />
          <span>Eval passed ({evalScore !== null ? evalScore.toFixed(2) : '—'} ≥ {threshold}) — Apply is now unlocked</span>
        </div>
        {perTraceScores.length > 0 && <div className="pl-6">{detailsButton}</div>}
        {evidenceModal}
      </div>
    )
  }

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center gap-2">
        <Lock className="h-4 w-4 text-amber-600" />
        <p className="text-sm font-semibold text-amber-800">Eval gate required before applying</p>
      </div>

      {/* Score status */}
      <div className="text-xs text-amber-700 space-y-1">
        <div className="flex justify-between">
          <span>Required score name</span>
          <code className="font-mono bg-amber-100 px-1.5 py-0.5 rounded text-amber-900">{scoreName}</code>
        </div>
        <div className="flex justify-between">
          <span>Current score</span>
          <span className="font-semibold">{evalScore !== null ? evalScore.toFixed(3) : 'none yet'}</span>
        </div>
        <div className="flex justify-between">
          <span>Required threshold</span>
          <span className="font-semibold">≥ {threshold}</span>
        </div>
      </div>

      {/* Run result feedback */}
      {runResult && (
        <p className="text-xs text-amber-700">
          Ran on {runResult.traces_sampled} traces · {runResult.scores_submitted} scored · mean {runResult.mean_score.toFixed(3)}
        </p>
      )}

      {/* Error */}
      {state === 'error' && errorMsg && (
        <p className="text-xs text-red-600">{errorMsg}</p>
      )}

      {/* Actions */}
      <div className="flex items-center gap-2 flex-wrap">
        <button
          onClick={handleRunEval}
          disabled={state === 'running'}
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold bg-amber-600 hover:bg-amber-700 text-white transition-colors disabled:opacity-60"
        >
          {state === 'running'
            ? <Loader2 className="h-3.5 w-3.5 animate-spin" />
            : <PlayCircle className="h-3.5 w-3.5" />
          }
          {state === 'running' ? 'Running eval…' : 'Run Eval'}
        </button>

        {detailsButton}

        <a
          href={scoresPageUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-amber-700 hover:bg-amber-100 transition-colors"
        >
          <ExternalLink className="h-3 w-3" />
          {langfuseUrl ? 'Open Langfuse →' : 'View eval scores →'}
        </a>
      </div>

      <p className="text-[11px] text-amber-600">Polling for score every 10s — Apply button unlocks automatically when gate passes.</p>
      {evidenceModal}
    </div>
  )
}
