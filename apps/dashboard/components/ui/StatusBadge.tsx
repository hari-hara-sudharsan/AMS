type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info'

const toneClass: Record<Tone, string> = {
  neutral: 'bg-canvas-100 text-graphite-700 ring-graphite-200/80',
  success: 'bg-success-50 text-success-700 ring-success-600/15',
  warning: 'bg-warning-50 text-warning-700 ring-warning-600/15',
  danger: 'bg-danger-50 text-danger-700 ring-danger-600/15',
  info: 'bg-accent-50 text-accent-700 ring-accent-500/20',
}

export function StatusBadge({
  children,
  tone = 'neutral',
  className = '',
}: {
  children: React.ReactNode
  tone?: Tone
  className?: string
}) {
  return (
    <span
      className={[
        'inline-flex items-center rounded-md px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ring-1 ring-inset',
        toneClass[tone],
        className,
      ].join(' ')}
    >
      {children}
    </span>
  )
}

/** Maps action-item quality_risk to badge tone. */
export function qualityRiskBadge(risk: string): { label: string; tone: Tone } {
  if (risk === 'none') return { label: 'Safe to apply', tone: 'success' }
  if (risk === 'eval_required') return { label: 'Eval required', tone: 'warning' }
  return { label: 'High risk', tone: 'danger' }
}
