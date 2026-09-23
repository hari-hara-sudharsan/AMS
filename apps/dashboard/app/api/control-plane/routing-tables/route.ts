import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

async function resolveProjectUuid(projectSlug: string): Promise<{ uuid: string } | { error: string; status: number }> {
  const aieBase = serviceBase('AIE_SERVICE_URL')
  const url = new URL('/projects/resolve', aieBase)
  url.searchParams.set('key', projectSlug)
  const resp = await fetch(url.toString())
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({}))
    return { error: (err as Record<string, string>).detail ?? `Project '${projectSlug}' not found`, status: 404 }
  }
  const { project_id } = await resp.json() as { project_id: string }
  return { uuid: project_id }
}

export async function GET(request: NextRequest) {
  const projectSlug = request.nextUrl.searchParams.get('project_id') ?? ''
  if (!projectSlug) return Response.json({ error: 'project_id required' }, { status: 400 })

  const resolved = await resolveProjectUuid(projectSlug)
  if ('error' in resolved) return Response.json({ error: resolved.error }, { status: resolved.status })

  const base = serviceBase('CONTROL_PLANE_URL')
  const url = new URL('/routing-tables/versions', base)
  url.searchParams.set('project_id', resolved.uuid)

  return proxyFetch(url.toString())
}

export async function POST(request: NextRequest) {
  const body = await request.json()
  const base = serviceBase('CONTROL_PLANE_URL')
  const resp = await fetch(new URL('/routing-tables', base).toString(), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return Response.json(await resp.json(), { status: resp.status })
}
