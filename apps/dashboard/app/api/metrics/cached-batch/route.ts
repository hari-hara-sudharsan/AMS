import { type NextRequest } from 'next/server'
import { serviceBase } from '../../_proxy'

// Proxies the economics batch cache-read: many cached metric payloads in one
// round-trip. Used by the overview "All Projects" view to avoid an N×M fan-out.
export async function GET(request: NextRequest) {
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const sp = request.nextUrl.searchParams
  const url = new URL('/metrics/cached-batch', base)
  for (const k of ['projects', 'endpoints', 'from', 'to']) {
    const v = sp.get(k)
    if (v) url.searchParams.set(k, v)
  }
  try {
    const resp = await fetch(url.toString(), { cache: 'no-store' })
    const body = await resp.json()
    return Response.json(body, { status: resp.status })
  } catch {
    // Degrade gracefully — caller falls back to per-item fetches.
    return Response.json({ window: '', results: {} }, { status: 200 })
  }
}
