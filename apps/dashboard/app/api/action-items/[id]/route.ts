import { type NextRequest } from 'next/server'

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params
  const sp = request.nextUrl.searchParams
  const projectId = sp.get('project_id') ?? ''

  const base = process.env.ACTION_ITEM_ENGINE_URL ?? 'http://localhost:8002'
  const url = new URL(`/action-items/${id}`, base)
  if (projectId) url.searchParams.set('project_id', projectId)

  const resp = await fetch(url.toString(), {
    headers: { 'X-AEP-API-Key': process.env.AEP_API_KEY! },
    cache: 'no-store',
  })
  return Response.json(await resp.json(), { status: resp.status })
}
