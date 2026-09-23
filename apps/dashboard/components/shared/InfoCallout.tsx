'use client'

interface Props {
  message: string
  icon?: string
}

export function InfoCallout({ message, icon = 'ℹ' }: Props) {
  return (
    <div className="flex items-start gap-3 rounded-lg bg-blue-50 px-4 py-3 text-sm text-blue-800">
      <span className="mt-0.5 shrink-0 text-base">{icon}</span>
      <span>{message}</span>
    </div>
  )
}
