'use client'
import { Button } from '@tremor/react'
import { RefreshCw } from 'lucide-react'

interface Props {
  title: string
  isRefreshing: boolean
  onRefresh: () => void
}

export function PageHeader({ title, isRefreshing, onRefresh }: Props) {
  return (
    <header className="flex items-center justify-between pb-6 border-b border-gray-200">
      <h1 className="text-[28px] font-semibold leading-tight text-gray-900">{title}</h1>
      <Button
        variant="light"
        icon={RefreshCw}
        iconPosition="left"
        loading={isRefreshing}
        disabled={isRefreshing}
        onClick={onRefresh}
        aria-label="Refresh Data"
      >
        {isRefreshing ? 'Refreshing…' : 'Refresh Data'}
      </Button>
    </header>
  )
}
