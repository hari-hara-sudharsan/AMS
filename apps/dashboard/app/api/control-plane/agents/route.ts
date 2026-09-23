import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(request: NextRequest) {
  const project_id = request.nextUrl.searchParams.get('project_id') ?? ''
  if (!project_id) return Response.json({ error: 'project_id required' }, { status: 400 })

  const base = serviceBase('CONTROL_PLANE_URL')
  const url = new URL('/agents', base)
  url.searchParams.set('project_id', project_id)

  return proxyFetch(url.toString())
}
