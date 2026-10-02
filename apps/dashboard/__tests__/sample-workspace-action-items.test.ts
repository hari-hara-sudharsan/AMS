import { describe, it, expect } from 'vitest'
import {
  getSampleWorkspaceActionItemById,
  listSampleWorkspaceActionItems,
} from '@/lib/sampleWorkspaceActionItems'
import { LEVERS } from '@/lib/levers'

describe('sample workspace action items', () => {
  it('returns open items across optimize levers', () => {
    const items = listSampleWorkspaceActionItems('', 'open')
    expect(items.length).toBeGreaterThanOrEqual(4)
    const kinds = new Set(items.map((i) => i.kind))
    for (const lever of LEVERS) {
      if (lever.key === 'multi-agent-optimization') continue
      const hasKind = lever.kinds.some((k) => kinds.has(k))
      expect(hasKind, `missing kind for lever ${lever.key}`).toBe(true)
    }
  })

  it('remaps project_id when a project filter is provided', () => {
    const items = listSampleWorkspaceActionItems('checkout', 'open')
    expect(items.every((i) => i.project_id === 'checkout')).toBe(true)
  })

  it('resolves detail by sample id', () => {
    const item = getSampleWorkspaceActionItemById('sample-enable-cache-coverage', 'checkout')
    expect(item?.kind).toBe('enable_cache')
    expect(item?.project_id).toBe('checkout')
  })
})
