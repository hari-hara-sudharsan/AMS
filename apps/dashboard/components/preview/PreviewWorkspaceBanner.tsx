'use client'

import { Sparkles } from 'lucide-react'

/** Subtle indicator that the workspace uses illustrative data (not live production telemetry). */
export function PreviewWorkspaceBanner() {
  return (
    <div
      className="flex items-center justify-center gap-2 border-b border-accent-500/15 bg-accent-500/[0.06] px-4 py-2 text-center"
      role="status"
    >
      <Sparkles className="h-3.5 w-3.5 text-accent-600 shrink-0" aria-hidden />
      <p className="text-caption font-medium text-graphite-700 tracking-wide">
        Sample workspace
        <span className="mx-2 text-graphite-300" aria-hidden>·</span>
        Illustrative enterprise portfolio
      </p>
    </div>
  )
}
