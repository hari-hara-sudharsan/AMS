import { describe, it, expect } from 'vitest'

describe('setup smoke tests', () => {
  it('vitest is running', () => {
    expect(true).toBe(true)
  })

  it('AEP_API_KEY must not be prefixed NEXT_PUBLIC_', () => {
    // Guard: if someone accidentally adds NEXT_PUBLIC_AEP_API_KEY it would leak
    // to the client bundle. This test flags the misconfiguration.
    const publicEnvKeys = Object.keys(process.env).filter((k) =>
      k.startsWith('NEXT_PUBLIC_AEP')
    )
    expect(publicEnvKeys).toHaveLength(0)
  })
})
