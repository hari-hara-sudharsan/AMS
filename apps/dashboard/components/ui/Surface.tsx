import { type ReactNode } from 'react'

type SurfaceProps = {
  children: ReactNode
  className?: string
  padding?: 'none' | 'sm' | 'md' | 'lg'
  as?: 'div' | 'section' | 'article'
}

const pad = {
  none: '',
  sm: 'p-4',
  md: 'p-5 md:p-6',
  lg: 'p-6 md:p-8',
}

/** Quiet elevated surface — border OR subtle fill, never both heavy. */
export function Surface({
  children,
  className = '',
  padding = 'md',
  as: Tag = 'div',
}: SurfaceProps) {
  return (
    <Tag
      className={[
        'rounded-2xl border border-graphite-200/80 bg-white/90 backdrop-blur-sm',
        'shadow-ams-sm',
        pad[padding],
        className,
      ].join(' ')}
    >
      {children}
    </Tag>
  )
}
