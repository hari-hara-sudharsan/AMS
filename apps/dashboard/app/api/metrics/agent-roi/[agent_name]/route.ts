import { proxyFetchSafe, serviceBase } from '../../../_proxy'

export async function GET(req: Request, { params }: { params: Promise<{ agent_name: string }> }) {
  const { agent_name } = await params
  const url = new URL(`/metrics/agent-roi/${encodeURIComponent(agent_name)}`, serviceBase('ECONOMICS_SERVICE_URL'))
  new URL(req.url).searchParams.forEach((v, k) => url.searchParams.set(k, v))
  return proxyFetchSafe(url.toString())
}
