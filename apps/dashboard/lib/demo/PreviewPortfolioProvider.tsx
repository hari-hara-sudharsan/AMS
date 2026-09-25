'use client'

import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import {
  isAmsPreviewMode,
  isSampleWorkspaceBuildFlag,
  setRuntimeSampleWorkspace,
} from './mode'
import { subscribePreviewState } from './store'

interface SampleWorkspaceContextValue {
  ready: boolean
  enabled: boolean
  revision: number
}

const SampleWorkspaceContext = createContext<SampleWorkspaceContextValue>({
  ready: true,
  enabled: false,
  revision: 0,
})

export function PreviewPortfolioProvider({ children }: { children: React.ReactNode }) {
  const buildEnabled = isSampleWorkspaceBuildFlag()
  const [ready, setReady] = useState(buildEnabled)
  const [enabled, setEnabled] = useState(buildEnabled)
  const [revision, setRevision] = useState(0)

  useEffect(() => {
    if (buildEnabled) {
      setRuntimeSampleWorkspace(true)
      setReady(true)
      setEnabled(true)
      return
    }

    let cancelled = false
    fetch('/api/sample-workspace/status', { cache: 'no-store' })
      .then((r) => r.json())
      .then((data: { enabled?: boolean }) => {
        if (cancelled) return
        const on = Boolean(data.enabled)
        setRuntimeSampleWorkspace(on)
        setEnabled(on)
        setReady(true)
      })
      .catch(() => {
        if (cancelled) return
        setRuntimeSampleWorkspace(false)
        setEnabled(false)
        setReady(true)
      })

    return () => {
      cancelled = true
    }
  }, [buildEnabled])

  useEffect(() => {
    if (!enabled) return
    return subscribePreviewState(() => setRevision((r) => r + 1))
  }, [enabled])

  const value = useMemo(
    () => ({ ready, enabled, revision }),
    [ready, enabled, revision],
  )

  return (
    <SampleWorkspaceContext.Provider value={value}>
      {children}
    </SampleWorkspaceContext.Provider>
  )
}

export function useSampleWorkspace(): SampleWorkspaceContextValue {
  return useContext(SampleWorkspaceContext)
}

/** @deprecated use useSampleWorkspace().revision */
export function usePreviewRevision(): number {
  return useContext(SampleWorkspaceContext).revision
}

export function usePreviewModeActive(): boolean {
  const { enabled, ready } = useSampleWorkspace()
  if (!ready) return isSampleWorkspaceBuildFlag()
  return enabled || isAmsPreviewMode()
}
