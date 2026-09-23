import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const projectId = sp.get('project_id') ?? ''
  const feature = sp.get('feature') ?? ''

  const base = serviceBase('AIE_SERVICE_URL')
  const url = new URL('/action-items/history', base)
  if (projectId) url.searchParams.set('project_id', projectId)
  if (feature) url.searchParams.set('feature', feature)

  const response = await proxyFetch(url.toString())
  if (!response.ok) {
    return Response.json({ history: [] })
  }
  return response
}
