'use client'
import { useState } from 'react'
import { Loader2, Zap, Lock } from 'lucide-react'
import type { QualityRisk } from '@/lib/types'

interface Props {
  id: string
  kind: string
  qualityRisk: QualityRisk
  evalScore?: number | null
  evalThreshold?: number
  onApply: (id: string) => Promise<void>
  className?: string
}

export function ApplyButton({
  id,
  kind,
  qualityRisk,
  evalScore,
  evalThreshold = 0.7,
  onApply,
  className,
}: Props) {
  const [isApplying, setIsApplying] = useState(false)

  const evalBlocked =
    qualityRisk === 'eval_required' &&
    (evalScore == null || evalScore < evalThreshold)

  const isDisabled = evalBlocked || isApplying

  const tooltipText = evalBlocked
    ? `Eval score required (${evalScore ?? 'pending'} / ${evalThreshold} needed)`
    : undefined

  const handleClick = async () => {
    if (isDisabled) return
    setIsApplying(true)
    try {
      await onApply(id)
    } finally {
      setIsApplying(false)
    }
  }

  if (evalBlocked) {
    return (
      <button
        disabled
        title={tooltipText}
        aria-label={`Apply blocked — eval required for ${kind}`}
        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium bg-amber-50 text-amber-600 border border-amber-200 cursor-not-allowed ${className ?? ''}`}
      >
        <Lock className="h-3 w-3" />
        Eval required
      </button>
    )
  }

  return (
    <button
      onClick={handleClick}
      disabled={isDisabled}
      aria-label={`Apply Change — ${kind}`}
      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all
        ${isApplying
          ? 'bg-blue-400 text-white cursor-not-allowed'
          : 'bg-blue-600 hover:bg-blue-700 active:scale-95 text-white shadow-sm hover:shadow-md'
        } ${className ?? ''}`}
    >
      {isApplying
        ? <Loader2 className="h-3 w-3 animate-spin" />
        : <Zap className="h-3 w-3" />
      }
      {isApplying ? 'Applying…' : 'Apply'}
    </button>
  )
}
