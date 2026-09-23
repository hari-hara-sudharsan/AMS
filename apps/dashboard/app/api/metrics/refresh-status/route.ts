import { serviceBase } from '../../_proxy'

// Reports the last refresh cycle + sync watermark for the "last synced X ago"
// label next to the Sync button. Proxies to Economics GET /metrics/refresh-status.
export async function GET() {
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/refresh-status', base)
  try {
    const resp = await fetch(url.toString(), {
      cache: 'no-store',
      signal: AbortSignal.timeout(15_000),
    })
    return Response.json(await resp.json(), { status: resp.status })
  } catch {
    return Response.json(
      { last_run_at: null, rows_synced: null, snapshots_written: null, duration_ms: null, error: null },
      { status: 200 },
    )
  }
}
