import { type NextRequest } from 'next/server'

export const maxDuration = 300

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params
  const base = process.env.ACTION_ITEM_ENGINE_URL ?? 'http://localhost:8002'
  const project_id = request.nextUrl.searchParams.get('project_id') ?? ''

  const url = new URL(`/action-items/${id}/trigger-eval`, base)
  if (project_id) url.searchParams.set('project_id', project_id)

  try {
    const resp = await fetch(url.toString(), { method: 'POST', cache: 'no-store' })
    const body = await resp.json()
    return Response.json(body, { status: resp.status })
  } catch (e) {
    return Response.json({ error: String(e) }, { status: 502 })
  }
}
