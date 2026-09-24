'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import {
  applyPreviewOptimization,
  approvePreviewAction,
  executePreviewAction,
  getPreviewState,
  markWalkthroughComplete,
  resetPreviewState,
  setPreviewScenario,
  setPreviewScenarioWithFeedback,
  restoreFailedModel,
  setWorkflowProgress,
  clearWorkflowProgress,
} from '@/lib/demo/store'
import { SAMPLE_ORG_NAME } from '@/lib/demo/workspace'
import { previewKpis } from '@/lib/demo/responses'
import {
  PREVIEW_MONTHLY_SAVINGS,
  PREVIEW_MONTHLY_SPEND_BASE,
  PREVIEW_MONTHLY_SPEND_OPTIMIZED,
  PREVIEW_SAVINGS_PCT,
} from '@/lib/demo/portfolio'
import { Surface } from '@/components/ui/Surface'
import { Play, RotateCcw, TrendingDown, Activity, AlertTriangle, Shield } from 'lucide-react'
import { usePreviewRevision } from '@/lib/demo/PreviewPortfolioProvider'

type Step = { label: string; ms: number }

const FULL_WALKTHROUGH: Step[] = [
  { label: 'Load enterprise portfolio', ms: 550 },
  { label: 'Analyze AI spend', ms: 550 },
  { label: 'Analyze usage', ms: 500 },
  { label: 'Detect anomalies', ms: 550 },
  { label: 'Analyze risk', ms: 500 },
  { label: 'Identify optimization opportunities', ms: 600 },
  { label: 'Generate recommendations', ms: 550 },
  { label: 'Evaluate governance policies', ms: 500 },
  { label: 'Generate action items', ms: 550 },
  { label: 'Approve selected recommendations', ms: 600 },
  { label: 'Execute optimization', ms: 700 },
  { label: 'Recalculate economics', ms: 550 },
  { label: 'Update risk posture', ms: 500 },
  { label: 'Show final impact', ms: 450 },
]

function fmtUsd(n: number) {
  if (n >= 1000) return `$${(n / 1000).toFixed(1)}K`
  return `$${n.toLocaleString()}`
}

export function PreviewControlCenter({ compact = false }: { compact?: boolean }) {
  const revision = usePreviewRevision()
  void revision
  const [running, setRunning] = useState(false)
  const [stepIndex, setStepIndex] = useState(-1)
  const [optPhase, setOptPhase] = useState<'idle' | 'running' | 'complete'>('idle')
  const [optStep, setOptStep] = useState(-1)
  const [summaryOpen, setSummaryOpen] = useState(false)
  const reducedMotion = useRef(false)

  useEffect(() => {
    reducedMotion.current = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  const kpis = previewKpis()

  const runOptimizationSequence = useCallback(async () => {
    setOptPhase('running')
    const steps = [
      'Analyzing 10 projects…',
      'Evaluating 4.76M requests…',
      'Comparing model utilization…',
      'Identifying expensive workloads…',
      'Evaluating routing alternatives…',
      'Calculating projected savings…',
      'Generating governance actions…',
      'Optimization complete.',
    ]
    const delay = reducedMotion.current ? 80 : 520
    for (let i = 0; i < steps.length; i++) {
      setOptStep(i)
      await new Promise((r) => setTimeout(r, delay))
    }
    setOptPhase('complete')
    setSummaryOpen(true)
  }, [])

  const applyOptimization = useCallback(() => {
    applyPreviewOptimization()
    const top = getPreviewState().actionItems.filter((i) => i.status === 'open').slice(0, 4)
    for (const item of top) {
      approvePreviewAction(item.id)
      executePreviewAction(item.id)
    }
    setSummaryOpen(false)
    setOptPhase('idle')
    setOptStep(-1)
  }, [])

  const runFullWalkthrough = useCallback(async () => {
    if (running) return
    setRunning(true)
    setStepIndex(0)
    resetPreviewState()
    const delay = (ms: number) =>
      new Promise((r) => setTimeout(r, reducedMotion.current ? Math.min(ms, 120) : ms))
    for (let i = 0; i < FULL_WALKTHROUGH.length; i++) {
      setStepIndex(i)
      setWorkflowProgress(i + 1, FULL_WALKTHROUGH[i].label)
      await delay(FULL_WALKTHROUGH[i].ms)
      if (i === 3) setPreviewScenarioWithFeedback('traffic_spike')
      if (i === 4) setPreviewScenario('none')
      if (i === 8) {
        const items = getPreviewState().actionItems.slice(0, 4)
        for (const item of items) approvePreviewAction(item.id)
      }
      if (i === 9) {
        applyPreviewOptimization()
        const items = getPreviewState().actionItems.slice(0, 4)
        for (const item of items) executePreviewAction(item.id)
      }
    }
    markWalkthroughComplete()
    clearWorkflowProgress()
    setRunning(false)
    setStepIndex(-1)
  }, [running])

  const reset = () => {
    resetPreviewState()
    setOptPhase('idle')
    setOptStep(-1)
    setSummaryOpen(false)
    setStepIndex(-1)
    setRunning(false)
  }

  const optSteps = [
    'Analyzing 10 projects…',
    'Evaluating 4.76M requests…',
    'Comparing model utilization…',
    'Identifying expensive workloads…',
    'Evaluating routing alternatives…',
    'Calculating projected savings…',
    'Generating governance actions…',
    'Optimization complete.',
  ]

  return (
    <Surface className={compact ? 'p-4 space-y-3' : 'p-5 space-y-4'}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-title-sm text-graphite-900">Portfolio walkthrough</p>
          <p className="mt-1 text-caption text-graphite-500 max-w-xl">
            {SAMPLE_ORG_NAME} — illustrative enterprise portfolio. Run a guided sequence across spend, risk,
            governance, and action items from one shared workspace state.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={runFullWalkthrough}
            disabled={running}
            className="inline-flex items-center gap-2 rounded-xl bg-graphite-950 px-4 py-2.5 text-sm font-medium text-white shadow-ams-sm hover:bg-graphite-900 disabled:opacity-60"
          >
            <Play className="h-4 w-4" />
            Run full workflow
          </button>
          <button
            type="button"
            onClick={reset}
            className="inline-flex items-center gap-2 rounded-xl border border-graphite-200 bg-white px-4 py-2.5 text-sm font-medium text-graphite-700 hover:bg-canvas-50"
          >
            <RotateCcw className="h-4 w-4" />
            Reset workspace
          </button>
        </div>
      </div>

      {!compact && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
          <div className="rounded-xl bg-canvas-50 px-3 py-2">
            <p className="text-caption text-graphite-500">Monthly spend</p>
            <p className="text-title-sm text-graphite-900">{fmtUsd(kpis.monthlySpend)}</p>
          </div>
          <div className="rounded-xl bg-canvas-50 px-3 py-2">
            <p className="text-caption text-graphite-500">Savings opportunity</p>
            <p className="text-title-sm text-emerald-700">{fmtUsd(kpis.savingsOpportunity)}</p>
          </div>
          <div className="rounded-xl bg-canvas-50 px-3 py-2">
            <p className="text-caption text-graphite-500">Pending actions</p>
            <p className="text-title-sm text-graphite-900">{kpis.pendingActions}</p>
          </div>
          <div className="rounded-xl bg-canvas-50 px-3 py-2">
            <p className="text-caption text-graphite-500">Risk exposure</p>
            <p className="text-title-sm text-graphite-900">{kpis.risk}</p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={runOptimizationSequence}
          disabled={optPhase === 'running'}
          className="inline-flex items-center gap-2 rounded-lg border border-graphite-200 px-3 py-2 text-sm text-graphite-700 hover:bg-canvas-50"
        >
          <TrendingDown className="h-4 w-4" />
          Run cost optimization
        </button>
        <button
          type="button"
          onClick={() => setPreviewScenarioWithFeedback('traffic_spike')}
          className="inline-flex items-center gap-2 rounded-lg border border-graphite-200 px-3 py-2 text-sm text-graphite-700 hover:bg-canvas-50"
        >
          <Activity className="h-4 w-4" />
          Traffic spike
        </button>
        <button
          type="button"
          onClick={() => setPreviewScenarioWithFeedback('model_failure')}
          className="inline-flex items-center gap-2 rounded-lg border border-graphite-200 px-3 py-2 text-sm text-graphite-700 hover:bg-canvas-50"
        >
          <AlertTriangle className="h-4 w-4" />
          Model unavailable
        </button>
        {getPreviewState().modelFailureModel && (
          <button
            type="button"
            onClick={() => restoreFailedModel()}
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-200 px-3 py-2 text-sm text-emerald-800 hover:bg-emerald-50"
          >
            Restore model
          </button>
        )}
        <button
          type="button"
          onClick={() => setPreviewScenarioWithFeedback('budget_breach')}
          className="inline-flex items-center gap-2 rounded-lg border border-graphite-200 px-3 py-2 text-sm text-graphite-700 hover:bg-canvas-50"
        >
          <Shield className="h-4 w-4" />
          Budget threshold
        </button>
      </div>

      {(running || getPreviewState().workflow.running) && stepIndex >= 0 && (
        <p className="text-sm text-accent-700 animate-pulse" aria-live="polite">
          Step {stepIndex + 1} of {FULL_WALKTHROUGH.length}: {FULL_WALKTHROUGH[stepIndex].label}…
        </p>
      )}
      {getPreviewState().workflow.running && stepIndex < 0 && (
        <p className="text-sm text-graphite-600" aria-live="polite">
          {getPreviewState().workflow.label}
        </p>
      )}

      {optPhase === 'running' && optStep >= 0 && (
        <p className="text-sm text-graphite-600" aria-live="polite">{optSteps[optStep]}</p>
      )}

      {summaryOpen && optPhase === 'complete' && (
        <div className="rounded-2xl border border-emerald-200/80 bg-emerald-50/50 p-4 space-y-3">
          <p className="text-title-sm text-graphite-900">Optimization complete</p>
          <div className="grid sm:grid-cols-2 gap-2 text-sm text-graphite-700">
            <p>Current monthly spend: {fmtUsd(PREVIEW_MONTHLY_SPEND_BASE)}</p>
            <p>Projected monthly spend: {fmtUsd(PREVIEW_MONTHLY_SPEND_OPTIMIZED)}</p>
            <p>Projected savings: {fmtUsd(PREVIEW_MONTHLY_SAVINGS)}</p>
            <p>Savings: {PREVIEW_SAVINGS_PCT.toFixed(1)}%</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setSummaryOpen(false)}
              className="rounded-lg border border-graphite-200 px-3 py-2 text-sm"
            >
              Review recommendations
            </button>
            <button
              type="button"
              onClick={applyOptimization}
              className="rounded-lg bg-graphite-950 px-3 py-2 text-sm text-white"
            >
              Apply changes
            </button>
          </div>
        </div>
      )}
    </Surface>
  )
}
