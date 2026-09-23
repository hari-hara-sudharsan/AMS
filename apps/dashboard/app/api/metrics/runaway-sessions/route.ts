import { type NextRequest } from 'next/server'
import { proxyFetchSafe, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const feature = sp.get('feature') ?? ''
  const from    = sp.get('from') ?? ''
  const to      = sp.get('to') ?? ''
  const limit   = sp.get('limit') ?? ''

  if (!project) return Response.json({ error: 'project required' }, { status: 400 })

  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/runaway-sessions', base)
  url.searchParams.set('project', project)
  if (feature) url.searchParams.set('feature', feature)
  if (from) url.searchParams.set('from', from)
  if (to) url.searchParams.set('to', to)
  if (limit) url.searchParams.set('limit', limit)

  return proxyFetchSafe(url.toString())
}
