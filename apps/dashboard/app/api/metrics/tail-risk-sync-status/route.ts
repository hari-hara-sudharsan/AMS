import { serviceBase } from '../../_proxy'

// Reports the last tail-risk refresh cycle for the "Synced Xm ago" label on the
// tail-risk page. Proxies to Economics GET /metrics/tail-risk-sync-status.
export async function GET() {
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/tail-risk-sync-status', base)
  try {
    const resp = await fetch(url.toString(), {
      cache: 'no-store',
      signal: AbortSignal.timeout(15_000),
    })
    return Response.json(await resp.json(), { status: resp.status })
  } catch {
    return Response.json(
      { last_run_at: null, snapshots_written: null, duration_ms: null, error: null },
      { status: 200 },
    )
  }
}
