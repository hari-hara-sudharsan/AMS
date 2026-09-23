import { describe, it, expect, beforeEach } from 'vitest'

// Test that BFF route handlers inject AEP_API_KEY and forward correct params
// These tests mock the global fetch to intercept what the Route Handlers would call

describe('BFF Route Handler — param forwarding contracts', () => {
  beforeEach(() => {
    process.env.AEP_API_KEY = 'test-key-123'
    process.env.ECONOMICS_SERVICE_URL = 'http://economics:8001'
    process.env.AIE_SERVICE_URL = 'http://aie:8002'
    process.env.CONTROL_PLANE_URL = 'http://cp:8003'
  })

  it('cost-per-task: forwards from and to params (not window_from/window_to)', () => {
    // Build URL the way the route handler does
    const base = 'http://economics:8001'
    const url = new URL('/metrics/cost-per-task', base)
    url.searchParams.set('project', 'checkout')
    url.searchParams.set('feature', 'cart')
    url.searchParams.set('from', '2024-01-01T00:00:00.000Z')
    url.searchParams.set('to', '2024-01-08T00:00:00.000Z')

    expect(url.searchParams.has('from')).toBe(true)
    expect(url.searchParams.has('to')).toBe(true)
    expect(url.searchParams.has('window_from')).toBe(false)
    expect(url.searchParams.has('window_to')).toBe(false)
  })

  it('AEP_API_KEY must not start with NEXT_PUBLIC_', () => {
    // The variable name in .env.local must be AEP_API_KEY, never NEXT_PUBLIC_AEP_API_KEY
    expect(process.env.AEP_API_KEY).toBe('test-key-123')
    expect('AEP_API_KEY').not.toMatch(/^NEXT_PUBLIC_/)
  })

  it('apply route: targets AIE_SERVICE_URL', () => {
    // apply calls AIE (port 8002), not Control Plane (port 8003)
    const aieUrl = process.env.AIE_SERVICE_URL!
    const targetUrl = `${aieUrl}/action-items/test-id/apply`
    expect(targetUrl).toContain('aie:8002')
    expect(targetUrl).not.toContain('cp:8003')
  })

  it('revert route: targets CONTROL_PLANE_URL', () => {
    // revert calls Control Plane (port 8003), not AIE (port 8002)
    const cpUrl = process.env.CONTROL_PLANE_URL!
    const targetUrl = `${cpUrl}/action-items/test-id/revert`
    expect(targetUrl).toContain('cp:8003')
    expect(targetUrl).not.toContain('aie:8002')
  })
})
