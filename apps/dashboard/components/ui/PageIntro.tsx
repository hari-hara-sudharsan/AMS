import { type ReactNode } from 'react'

type PageIntroProps = {
  /** Omit or hide when the app shell already shows the page title. */
  title?: string
  showTitle?: boolean
  description?: string
  actions?: ReactNode
  eyebrow?: string
}

export function PageIntro({
  title,
  showTitle = true,
  description,
  actions,
  eyebrow,
}: PageIntroProps) {
  const renderTitle = showTitle && title
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between mb-8 md:mb-10">
      <div className="max-w-2xl space-y-2">
        {eyebrow && (
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-graphite-500">
            {eyebrow}
          </p>
        )}
        {renderTitle ? (
          <h1 className="text-display-sm md:text-display text-graphite-950 tracking-tight text-balance">
            {title}
          </h1>
        ) : null}
        {description && (
          <p className="text-body-md text-graphite-600 leading-relaxed max-w-xl">
            {description}
          </p>
        )}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </header>
  )
}
