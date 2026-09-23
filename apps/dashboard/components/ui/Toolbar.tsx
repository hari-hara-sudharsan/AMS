import { type ReactNode } from 'react'

/** Horizontal filter / context bar used at the top of data screens. */
export function Toolbar({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={[
        'flex flex-wrap items-center gap-2.5 rounded-2xl border border-graphite-200/70',
        'bg-white/80 backdrop-blur-md px-3 py-2.5 shadow-ams-sm',
        className,
      ].join(' ')}
    >
      {children}
    </div>
  )
}

export function SegmentedControl<T extends string>({
  value,
  options,
  onChange,
  'aria-label': ariaLabel,
}: {
  value: T
  options: readonly T[]
  onChange: (v: T) => void
  'aria-label'?: string
}) {
  return (
    <div
      className="flex h-9 items-center gap-0.5 rounded-xl bg-canvas-100 p-1 flex-shrink-0"
      role="group"
      aria-label={ariaLabel ?? 'Time range'}
    >
      {options.map((opt) => (
        <button
          key={opt}
          type="button"
          onClick={() => onChange(opt)}
          aria-pressed={value === opt}
          className={[
            'h-7 min-w-[2.5rem] rounded-lg px-3 text-xs font-medium transition-all duration-200',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/35',
            value === opt
              ? 'bg-white text-graphite-950 shadow-ams-sm'
              : 'text-graphite-500 hover:text-graphite-800',
          ].join(' ')}
        >
          {opt}
        </button>
      ))}
    </div>
  )
}
