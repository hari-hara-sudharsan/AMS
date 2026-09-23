import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET() {
  const base = serviceBase('CONTROL_PLANE_URL')
  const url = new URL('/discovery/pending', base)
  return proxyFetch(url.toString())
}
