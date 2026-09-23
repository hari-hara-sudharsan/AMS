import { type NextRequest } from 'next/server'

export async function GET(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  const project = sp.get('project') ?? ''
  const feature = sp.get('feature') ?? ''

  if (!project || !feature) {
    return Response.json({ error: 'project and feature required' }, { status: 400 })
  }

  const base = process.env.ACTION_ITEM_ENGINE_URL ?? 'http://localhost:8002'
  const url = new URL('/action-items/system-prompt', base)
  url.searchParams.set('project', project)
  url.searchParams.set('feature', feature)

  const resp = await fetch(url.toString(), { cache: 'no-store' })
  return Response.json(await resp.json(), { status: resp.status })
}
