'use client'

import { Dialog, DialogBackdrop, DialogPanel } from '@headlessui/react'
import { useEffect, useState } from 'react'
import type { PreviewAgentRuntime } from '@/lib/demo/store'

const STEPS = [
  'Started',
  'Loaded portfolio',
  'Analyzed 10 projects',
  'Evaluated 4.76M requests',
  'Detected 12 opportunities',
  'Generated 7 actions',
  'Completed',
]

export function AgentRunDrawer({
  agent,
  open,
  onClose,
}: {
  agent: PreviewAgentRuntime | null
  open: boolean
  onClose: () => void
}) {
  const [step, setStep] = useState(0)
  const [done, setDone] = useState(false)

  useEffect(() => {
    if (!open || !agent) return
    setStep(0)
    setDone(false)
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const delay = reduced ? 60 : 400
    let i = 0
    const t = setInterval(() => {
      i += 1
      setStep(i)
      if (i >= STEPS.length - 1) {
        clearInterval(t)
        setDone(true)
      }
    }, delay)
    return () => clearInterval(t)
  }, [open, agent])

  if (!agent) return null

  return (
    <Dialog open={open} onClose={onClose} className="relative z-50">
      <DialogBackdrop className="fixed inset-0 bg-graphite-950/30 backdrop-blur-sm" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="w-full max-w-md rounded-2xl bg-white shadow-ams-lg p-6">
          <p className="text-caption text-graphite-500">Agent execution</p>
          <h2 className="text-title-sm text-graphite-950 mt-1">{agent.name}</h2>
          <ol className="mt-4 space-y-2 text-sm" aria-live="polite">
            {STEPS.map((label, idx) => (
              <li key={label} className={idx <= step ? 'text-graphite-900' : 'text-graphite-300'}>
                {idx < step ? '✓' : idx === step ? '→' : '·'} {label}
              </li>
            ))}
          </ol>
          {done && <p className="mt-4 text-emerald-700 text-sm font-medium">Run completed successfully.</p>}
          <button type="button" onClick={onClose} className="mt-6 w-full rounded-xl border border-graphite-200 py-2.5 text-sm font-medium">
            Close
          </button>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
