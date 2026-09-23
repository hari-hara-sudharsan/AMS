import { serviceBase } from '../../_proxy'

// Manual Sync button for the tail-risk page: kicks off a background refresh of
// tail-risk and runaway-sessions cache entries. Returns immediately with
// { status: 'started' } — poll GET /api/metrics/tail-risk-sync-status for completion.
export async function POST() {
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/tail-risk-sync', base)
  try {
    const resp = await fetch(url.toString(), {
      method: 'POST',
      cache: 'no-store',
      signal: AbortSignal.timeout(30_000),
    })
    return Response.json(await resp.json(), { status: resp.status })
  } catch (err) {
    return Response.json(
      { error: 'tail-risk sync failed', detail: err instanceof Error ? err.message : 'unknown' },
      { status: 502 },
    )
  }
}
