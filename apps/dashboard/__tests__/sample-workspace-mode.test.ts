import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import {
  getRuntimeSampleWorkspace,
  isAmsPreviewMode,
  isSampleWorkspaceBuildFlag,
  setRuntimeSampleWorkspace,
} from '../lib/demo/mode'

describe('sample workspace mode', () => {
  const prev = process.env.NEXT_PUBLIC_AMS_DEMO_MODE

  beforeEach(() => {
    setRuntimeSampleWorkspace(false)
  })

  afterEach(() => {
    process.env.NEXT_PUBLIC_AMS_DEMO_MODE = prev
    setRuntimeSampleWorkspace(false)
  })

  it('enables preview after runtime bootstrap', () => {
    process.env.NEXT_PUBLIC_AMS_DEMO_MODE = 'false'
    expect(isSampleWorkspaceBuildFlag()).toBe(false)
    expect(isAmsPreviewMode()).toBe(false)
    setRuntimeSampleWorkspace(true)
    expect(isAmsPreviewMode()).toBe(true)
    expect(getRuntimeSampleWorkspace()).toBe(true)
  })
})
