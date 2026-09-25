import { describe, it, expect } from 'vitest'
import { resolveLoginNextPath } from '../lib/auth/loginNextPath'

describe('resolveLoginNextPath', () => {
  it('defaults missing or root next to /overview', () => {
    expect(resolveLoginNextPath(null)).toBe('/overview')
    expect(resolveLoginNextPath(undefined)).toBe('/overview')
    expect(resolveLoginNextPath('')).toBe('/overview')
    expect(resolveLoginNextPath('/')).toBe('/overview')
  })

  it('preserves valid internal app paths', () => {
    expect(resolveLoginNextPath('/overview')).toBe('/overview')
    expect(resolveLoginNextPath('/attribution')).toBe('/attribution')
    expect(resolveLoginNextPath('/optimize')).toBe('/optimize')
    expect(resolveLoginNextPath('/tail-risk')).toBe('/tail-risk')
  })

  it('rejects external and unsafe redirect targets', () => {
    expect(resolveLoginNextPath('https://evil.example/phish')).toBe('/overview')
    expect(resolveLoginNextPath('//evil.example/path')).toBe('/overview')
    expect(resolveLoginNextPath('/\\evil')).toBe('/overview')
    expect(resolveLoginNextPath('/login')).toBe('/overview')
  })
})
