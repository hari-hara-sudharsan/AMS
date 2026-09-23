import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { proxyFetch, proxyFetchSafe } from '@/app/api/_proxy'

// Verifies the proxy helpers bound every upstream fetch with a configurable
// timeout (PROXY_UPSTREAM_TIMEOUT_MS, default 15000). When a backend hangs
// (observed DB-pool starvation), proxyFetch must return a JSON 504 and
// proxyFetchSafe must fall back to its safe 200/null contract — instead of
// hanging the browser request for the full upstream duration.

// A fetch mock that never resolves on its own; it only rejects once the
// request's AbortSignal fires (mirroring real fetch abort semantics).
function hangingFetch() {
  return vi.fn((_url: string, init?: RequestInit) => {
    return new Promise<Response>((_resolve, reject) => {
      const signal = init?.signal
      if (signal) {
        signal.addEventListener('abort', () =>
          reject(signal.reason ?? new DOMException('aborted', 'AbortError')),
        )
      }
    })
  }) as unknown as typeof fetch
}

describe('_proxy upstream timeout', () => {
  beforeEach(() => {
    process.env.AEP_API_KEY = 'test-key'
    delete process.env.PROXY_UPSTREAM_TIMEOUT_MS
  })

  afterEach(() => {
    vi.useRealTimers()
    delete process.env.PROXY_UPSTREAM_TIMEOUT_MS
  })

  it('proxyFetch resolves a JSON 504 once the 15s timeout elapses', async () => {
    vi.useFakeTimers()
    global.fetch = hangingFetch()

    const pending = proxyFetch('http://economics:8001/metrics/x')
    await vi.advanceTimersByTimeAsync(15_001)
    const res = await pending

    expect(res.status).toBe(504)
    expect(await res.json()).toEqual({ error: 'upstream timeout' })
  })

  it('proxyFetch leaves the fast success path byte-identical', async () => {
    global.fetch = vi.fn(async () =>
      new Response(JSON.stringify({ project: 'p1', total_cost_usd: 42 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ) as typeof fetch

    const res = await proxyFetch('http://economics:8001/metrics/x')
    expect(res.status).toBe(200)
    expect(await res.json()).toEqual({ project: 'p1', total_cost_usd: 42 })
  })

  it('proxyFetch still returns 503 (not 504) for a non-timeout failure', async () => {
    global.fetch = vi.fn().mockRejectedValue(new Error('ECONNREFUSED')) as typeof fetch

    const res = await proxyFetch('http://economics:8001/metrics/x')
    expect(res.status).toBe(503)
    expect((await res.json()).error).toBe('Backend unreachable')
  })

  it('proxyFetchSafe falls back to its safe 200/null shape on timeout', async () => {
    vi.useFakeTimers()
    global.fetch = hangingFetch()

    const pending = proxyFetchSafe('http://economics:8001/metrics/x')
    await vi.advanceTimersByTimeAsync(15_001)
    const res = await pending

    expect(res.status).toBe(200)
    expect(await res.json()).toBeNull()
  })

  it('honours PROXY_UPSTREAM_TIMEOUT_MS override', async () => {
    process.env.PROXY_UPSTREAM_TIMEOUT_MS = '500'
    vi.useFakeTimers()
    global.fetch = hangingFetch()

    const pending = proxyFetch('http://economics:8001/metrics/x')
    // Not yet elapsed at 400ms.
    await vi.advanceTimersByTimeAsync(400)
    // Elapsed after crossing 500ms.
    await vi.advanceTimersByTimeAsync(200)
    const res = await pending

    expect(res.status).toBe(504)
    expect(await res.json()).toEqual({ error: 'upstream timeout' })
  })
})
