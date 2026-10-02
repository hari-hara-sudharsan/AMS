import { type NextRequest } from 'next/server'
import { shouldUseSampleWorkspaceAuth } from '@/lib/auth/sampleWorkspaceEnv'
import { listSampleWorkspaceActionItems } from '@/lib/sampleWorkspaceActionItems'
import { proxyFetch, serviceBase } from '../_proxy'

function sampleListResponse(project: string, status: string) {
  const items = listSampleWorkspaceActionItems(project, status)
  return Response.json({ items, total: items.length })
}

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
    if (shouldUseSampleWorkspaceAuth()) {
      return sampleListResponse(project, status)
    }
    return Response.json({ items: [], total: 0 })
  }

  if (shouldUseSampleWorkspaceAuth()) {
    try {
      const data = (await response.clone().json()) as { items?: unknown[] }
      if (!Array.isArray(data.items) || data.items.length === 0) {
        return sampleListResponse(project, status)
      }
    } catch {
      return sampleListResponse(project, status)
    }
  }

  return response
}
