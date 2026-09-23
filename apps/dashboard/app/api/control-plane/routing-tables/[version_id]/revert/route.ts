export async function POST(
  request: Request,
  { params }: { params: Promise<{ version_id: string }> },
) {
  const { version_id } = await params
  const sp = new URL(request.url).searchParams
  const projectId = sp.get('project_id') ?? ''

  const base = process.env.CONTROL_PLANE_URL ?? 'http://localhost:8003'
  const url = new URL(`/routing-tables/${version_id}/revert`, base)
  if (projectId) url.searchParams.set('project_id', projectId)

  const resp = await fetch(url.toString(), {
    method: 'POST',
  })
  return Response.json(await resp.json(), { status: resp.status })
}
