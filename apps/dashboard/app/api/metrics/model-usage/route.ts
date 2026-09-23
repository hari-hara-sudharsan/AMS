import { type NextRequest } from 'next/server'
import { proxyFetchSafe, serviceBase } from '../../_proxy'

// Model Usage chart — cost/token usage by model over time, sourced from Langfuse
// (via the economics service, which caches it). project is optional (defaults to
// 'all' on the economics side).
export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const window  = sp.get('window') ?? '7d'
  const from    = sp.get('from') ?? ''
  const to      = sp.get('to') ?? ''

  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/model-usage', base)
  if (project) url.searchParams.set('project', project)
  url.searchParams.set('window', window)
  if (from) url.searchParams.set('from', from)
  if (to) url.searchParams.set('to', to)

  return proxyFetchSafe(url.toString())
}
