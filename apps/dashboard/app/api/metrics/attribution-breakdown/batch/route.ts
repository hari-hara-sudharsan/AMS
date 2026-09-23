import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const projects = sp.get('projects') ?? ''
  const from     = sp.get('from') ?? ''
  const to       = sp.get('to') ?? ''

  if (!projects) return Response.json({ error: 'projects required' }, { status: 400 })

  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/attribution-breakdown/batch', base)
  url.searchParams.set('projects', projects)
  if (from) url.searchParams.set('from', from)
  if (to) url.searchParams.set('to', to)

  return proxyFetch(url.toString())
}
