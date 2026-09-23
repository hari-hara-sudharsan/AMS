'use client'

import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import { isAmsPreviewMode } from './mode'
import { subscribePreviewState } from './store'

const PreviewRevisionContext = createContext(0)

export function PreviewPortfolioProvider({ children }: { children: React.ReactNode }) {
  const [revision, setRevision] = useState(0)
  const enabled = isAmsPreviewMode()

  useEffect(() => {
    if (!enabled) return
    return subscribePreviewState(() => setRevision((r) => r + 1))
  }, [enabled])

  const value = useMemo(() => revision, [revision])

  if (!enabled) return <>{children}</>

  return <PreviewRevisionContext.Provider value={value}>{children}</PreviewRevisionContext.Provider>
}

export function usePreviewRevision(): number {
  return useContext(PreviewRevisionContext)
}
