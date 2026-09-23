import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const base = serviceBase('ECONOMICS_SERVICE_URL')
  const url = new URL('/metrics/overview-v2', base)
  for (const key of ['project', 'window', 'from', 'to']) {
    const value = sp.get(key)
    if (value) url.searchParams.set(key, value)
  }
  return proxyFetch(url.toString(), { signal: request.signal })
}
