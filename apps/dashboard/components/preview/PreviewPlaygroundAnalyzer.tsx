'use client'

import { useState } from 'react'
import { Surface } from '@/components/ui/Surface'
import { StatusBadge } from '@/components/ui/StatusBadge'

const DEFAULT_PROMPT = 'Summarize the latest customer claim.'

export function PreviewPlaygroundAnalyzer() {
  const [prompt, setPrompt] = useState(DEFAULT_PROMPT)
  const [result, setResult] = useState<null | {
    intent: string
    complexity: string
    model: string
    cost: number
    risk: string
    policy: string
    response: string
  }>(null)
  const [running, setRunning] = useState(false)

  const analyze = async () => {
    setRunning(true)
    setResult(null)
    await new Promise((r) => setTimeout(r, 900))
    setResult({
      intent: 'Document summarization',
      complexity: 'Medium',
      model: 'Claude Sonnet',
      cost: 0.018,
      risk: 'Low',
      policy: 'PASS',
      response:
        'Illustrative summary: the claim involves property damage with moderate complexity; recommended next steps include document verification and adjuster review. (Sample output — no live model was invoked.)',
    })
    setRunning(false)
  }

  return (
    <Surface className="p-5 space-y-4 mb-6">
      <p className="text-title-sm text-graphite-900">Request analyzer</p>
      <p className="text-caption text-graphite-500">
        Walk through routing, policy, and cost estimates using the same illustrative portfolio context.
      </p>
      <textarea
        className="w-full min-h-[88px] rounded-xl border border-graphite-200 px-3 py-2 text-sm"
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
      />
      <button
        type="button"
        disabled={running}
        onClick={analyze}
        className="rounded-xl bg-graphite-950 px-4 py-2.5 text-sm font-medium text-white disabled:opacity-60"
      >
        {running ? 'Analyzing…' : 'Analyze request'}
      </button>
      {result && (
        <div className="rounded-xl border border-graphite-200/80 bg-canvas-50 p-4 space-y-3 text-sm">
          <div className="flex flex-wrap gap-2">
            <StatusBadge tone="neutral">Intent · {result.intent}</StatusBadge>
            <StatusBadge tone="neutral">Complexity · {result.complexity}</StatusBadge>
            <StatusBadge tone="success">Policy · {result.policy}</StatusBadge>
          </div>
          <p>Recommended model · {result.model}</p>
          <p>Estimated cost · ${result.cost.toFixed(3)}</p>
          <p>Risk · {result.risk}</p>
          <p className="text-graphite-600 border-t border-graphite-200 pt-3">{result.response}</p>
        </div>
      )}
    </Surface>
  )
}
