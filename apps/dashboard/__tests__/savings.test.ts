import { describe, it, expect } from 'vitest'
import { effectiveSavingsYr, effectiveSavingsMo, effectiveSavingsBand } from '@/lib/savings'
import type { ActionItemRow } from '@/lib/types'

const item = (p: Partial<ActionItemRow>): ActionItemRow => ({
  id: 'x', project_id: 'p', kind: 'prompt_compress', scope: {}, est_savings_usd_yr: 0,
  quality_risk: 'none', status: 'open', payload: {}, created_at: null, resolved_at: null,
  ...p,
}) as ActionItemRow

describe('effectiveSavingsYr (shared by Overview + Optimize)', () => {
  it('uses the stored est_savings when present and > 0', () => {
    expect(effectiveSavingsYr(item({ est_savings_usd_yr: 120 }))).toBe(120)
  })

  it('derives model_downgrade savings from payload when stored value is 0 (not $0)', () => {
    const v = effectiveSavingsYr(item({ kind: 'model_downgrade', est_savings_usd_yr: 0, payload: {} }))
    expect(v).toBeGreaterThan(0)
  })

  it('returns 0 for a non-derivable kind with no stored savings', () => {
    expect(effectiveSavingsYr(item({ kind: 'enable_cache', est_savings_usd_yr: 0 }))).toBe(0)
  })

  it('always returns 0 for enable_cache even when a savings figure is stored', () => {
    expect(effectiveSavingsYr(item({ kind: 'enable_cache', est_savings_usd_yr: 200 }))).toBe(0)
    expect(effectiveSavingsYr(item({
      kind: 'enable_cache', est_savings_usd_yr: 0,
      payload: { savings_band: { low: 30, mid: 50, high: 70 } },
    }))).toBe(0)
  })
})

describe('savings_band — MID canonical headline + low–high range', () => {
  const banded = item({
    kind: 'model_downgrade',
    est_savings_usd_yr: 72.05, // legacy stored value = band.low
    payload: { savings_band: { low: 72.05, mid: 120.08, high: 168.11 } },
  })

  it('prefers savings_band.mid (point estimate) over the stored low band', () => {
    // The card used to show 72.05 (low); it must now show the mid point estimate.
    expect(effectiveSavingsYr(banded)).toBe(120.08)
  })

  it('effectiveSavingsMo is mid / 12 (matches the modal headline)', () => {
    expect(effectiveSavingsMo(banded)).toBeCloseTo(120.08 / 12, 6)
  })

  it('effectiveSavingsBand returns the backend band verbatim', () => {
    expect(effectiveSavingsBand(banded)).toEqual({ low: 72.05, mid: 120.08, high: 168.11 })
  })

  it('synthesises a ±40% band around the point value when payload has none', () => {
    const b = effectiveSavingsBand(item({ est_savings_usd_yr: 100, payload: {} }))
    expect(b.mid).toBe(100)
    expect(b.low).toBeCloseTo(60, 6)
    expect(b.high).toBeCloseTo(140, 6)
  })

  it('derives a band mid from a partial payload (only mid present)', () => {
    const partial = item({ kind: 'model_downgrade', est_savings_usd_yr: 0, payload: { savings_band: { mid: 200 } } })
    expect(effectiveSavingsYr(partial)).toBe(200)
    const b = effectiveSavingsBand(partial)
    expect(b.low).toBeCloseTo(120, 6)
    expect(b.high).toBeCloseTo(280, 6)
  })
})
