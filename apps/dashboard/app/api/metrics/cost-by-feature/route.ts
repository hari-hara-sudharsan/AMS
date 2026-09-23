import { type NextRequest } from 'next/server'
import { proxyFetchSafe, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const from    = sp.get('from') ?? ''
  const to      = sp.get('to') ?? ''

  if (!project) return Response.json({ error: 'project required' }, { status: 400 })

  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/cost-by-feature', base)
  url.searchParams.set('project', project)
  if (from) url.searchParams.set('from', from)
  if (to) url.searchParams.set('to', to)

  return proxyFetchSafe(url.toString())
}
