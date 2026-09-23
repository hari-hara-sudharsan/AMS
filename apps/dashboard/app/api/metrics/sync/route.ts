import { serviceBase } from '../../_proxy'

// Manual Sync button: pull new LiteLLM spend logs into the Postgres read model
// and rebuild every overview snapshot now. Proxies to Economics POST /metrics/sync.
export async function POST() {
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/sync', base)
  try {
    const resp = await fetch(url.toString(), {
      method: 'POST',
      cache: 'no-store',
      // The full refresh cycle can take ~90s on a cold/high-latency DB.
      signal: AbortSignal.timeout(150_000),
    })
    return Response.json(await resp.json(), { status: resp.status })
  } catch (err) {
    return Response.json(
      { error: 'sync failed', detail: err instanceof Error ? err.message : 'unknown' },
      { status: 502 },
    )
  }
}
