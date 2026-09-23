import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const base = serviceBase('CONTROL_PLANE_URL')
  const url = new URL('/discovery/agents', base)
  // Forward all query params from the incoming request
  request.nextUrl.searchParams.forEach((value, key) => {
    url.searchParams.set(key, value)
  })
  return proxyFetch(url.toString())
}
