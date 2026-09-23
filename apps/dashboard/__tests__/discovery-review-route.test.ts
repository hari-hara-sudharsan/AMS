import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { POST } from '@/app/api/discovery/review/route'

describe('discovery review route handler', () => {
  beforeEach(() => {
    process.env.AEP_API_KEY = 'dashboard-key'
    process.env.CONTROL_PLANE_URL = 'http://control-plane:8003'
    process.env.LITELLM_MASTER_KEY = 'master-key'
  })

  it('forwards review requests to Control Plane with the master-key header', async () => {
    global.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ results: [{ fingerprint: 'fp-1', status: 'accepted' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ) as typeof fetch

    const req = new NextRequest('http://localhost/api/discovery/review', {
      method: 'POST',
      body: JSON.stringify({ items: [{ fingerprint: 'fp-1', action: 'accept' }] }),
      headers: { 'Content-Type': 'application/json' },
    })

    const res = await POST(req)
    expect(res.status).toBe(200)
    expect(global.fetch).toHaveBeenCalledWith(
      'http://control-plane:8003/discovery/review',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({
          'Content-Type': 'application/json',
          'X-AEP-Master-Key': 'master-key',
          'X-AEP-API-Key': 'dashboard-key',
        }),
        body: JSON.stringify({ items: [{ fingerprint: 'fp-1', action: 'accept' }] }),
      }),
    )
  })
})
