import { proxyFetch, proxyFetchSafe, serviceBase } from '../../_proxy'

export async function GET(req: Request) {
  const url = new URL('/metrics/agent-roi', serviceBase('ECONOMICS_SERVICE_URL'))
  new URL(req.url).searchParams.forEach((v, k) => url.searchParams.set(k, v))
  return proxyFetchSafe(url.toString(), 30_000)
}

export async function POST() {
  return proxyFetch(new URL('/metrics/agent-roi/refresh', serviceBase('ECONOMICS_SERVICE_URL')).toString(), { method: 'POST' })
}
