import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { GET } from '@/app/api/metrics/attribution-breakdown/route'

// Verifies the refactored bypass route now flows through the _proxy helper:
// upstream failures become a clean JSON 5xx (never a thrown 500), and successful
// payloads are passed through unchanged.
describe('attribution-breakdown route handler (proxyFetch-backed)', () => {
  beforeEach(() => {
    process.env.AEP_API_KEY = 'test-key'
    process.env.ECONOMICS_SERVICE_URL = 'http://economics:8001'
  })

  const req = () =>
    new NextRequest('http://localhost/api/metrics/attribution-breakdown?project=p1&from=a&to=b')

  it('returns a JSON 503 (not a thrown 500) when the upstream is unreachable', async () => {
    global.fetch = vi.fn().mockRejectedValue(new Error('ECONNREFUSED')) as typeof fetch

    const res = await GET(req())
    expect(res.status).toBe(503)
    const body = await res.json()
    expect(body.error).toBeTruthy()
  })

  it('passes the upstream JSON payload through unchanged on success', async () => {
    global.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ project: 'p1', total_cost_usd: 42 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ) as typeof fetch

    const res = await GET(req())
    expect(res.status).toBe(200)
    const body = await res.json()
    expect(body).toEqual({ project: 'p1', total_cost_usd: 42 })
  })

  it('rejects a missing project with 400 before any fetch', async () => {
    global.fetch = vi.fn() as typeof fetch
    const res = await GET(new NextRequest('http://localhost/api/metrics/attribution-breakdown'))
    expect(res.status).toBe(400)
    expect(global.fetch).not.toHaveBeenCalled()
  })
})
