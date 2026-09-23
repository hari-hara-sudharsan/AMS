'use client'

import { AlertCircle } from 'lucide-react'

type ErrorStateProps = {
  title?: string
  message: string
  onRetry?: () => void
  detail?: string
}

export function ErrorState({
  title = 'Something went wrong',
  message,
  onRetry,
  detail,
}: ErrorStateProps) {
  return (
    <div
      className="rounded-2xl border border-danger-200/80 bg-danger-50/40 px-5 py-4 flex gap-3"
      role="alert"
    >
      <AlertCircle className="shrink-0 text-danger-600 mt-0.5" size={18} strokeWidth={1.75} aria-hidden />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm font-semibold text-graphite-900">{title}</p>
        <p className="text-sm text-graphite-600 leading-relaxed">{message}</p>
        {detail && (
          <p className="text-xs font-mono text-graphite-400 break-all border-t border-danger-100/80 pt-2 mt-2">
            {detail}
          </p>
        )}
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="text-sm font-medium text-danger-700 hover:text-danger-800 underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger-300 rounded"
          >
            Try again
          </button>
        )}
      </div>
    </div>
  )
}
