import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const status  = sp.get('status') ?? 'open'

  const base = serviceBase('AIE_SERVICE_URL')
  const url = new URL('/action-items', base)
  if (project) url.searchParams.set('project_id', project)
  url.searchParams.set('status', status)

  const response = await proxyFetch(url.toString())
  if (!response.ok) {
    // Transient upstream failures (AIE 503 on DB slot exhaustion) are common
    // and short — retry once before degrading to an empty list, so the
    // overview's waste KPI doesn't flash to $0 on a single blip.
    if (response.status >= 500) {
      await new Promise(r => setTimeout(r, 300))
      const retry = await proxyFetch(url.toString())
      if (retry.ok) return retry
    }
    return Response.json({ items: [], total: 0 })
  }
  return response
}
