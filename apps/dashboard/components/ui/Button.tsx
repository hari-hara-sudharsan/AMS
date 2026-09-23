import { type ButtonHTMLAttributes, type ReactNode } from 'react'

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost'
type Size = 'sm' | 'md'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant
  size?: Size
  loading?: boolean
  children: ReactNode
}

const variantClass: Record<Variant, string> = {
  primary: 'ams-btn-primary',
  secondary:
    'inline-flex items-center justify-center gap-2 rounded-xl border border-graphite-200 bg-white px-4 py-2.5 text-sm font-medium text-graphite-800 hover:bg-canvas-50 disabled:opacity-50 disabled:cursor-not-allowed ams-focus-ring transition-colors duration-200',
  danger:
    'inline-flex items-center justify-center gap-2 rounded-xl bg-danger-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-danger-700 disabled:opacity-50 disabled:cursor-not-allowed ams-focus-ring transition-colors duration-200',
  ghost:
    'inline-flex items-center justify-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-graphite-600 hover:bg-canvas-100 hover:text-graphite-900 disabled:opacity-50 ams-focus-ring transition-colors duration-200',
}

const sizeClass: Record<Size, string> = {
  sm: 'text-xs !py-2 !px-3',
  md: '',
}

export function Button({
  variant = 'secondary',
  size = 'md',
  loading = false,
  disabled,
  className = '',
  children,
  type = 'button',
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={[variantClass[variant], size === 'sm' ? sizeClass.sm : '', className].join(' ')}
      {...rest}
    >
      {loading ? <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden /> : null}
      {children}
    </button>
  )
}
