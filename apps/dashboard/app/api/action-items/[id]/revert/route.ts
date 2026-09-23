export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  const sp = new URL(request.url).searchParams
  const projectId = sp.get('project_id') ?? ''

  const aieUrl = process.env.ACTION_ITEM_ENGINE_URL ?? process.env.AIE_SERVICE_URL ?? 'http://localhost:8002'
  const url = `${aieUrl}/action-items/${id}/revert`
  const urlWithParams = projectId ? `${url}?project_id=${projectId}` : url

  const resp = await fetch(urlWithParams, {
    method: 'POST',
    headers: { 'X-AEP-API-Key': process.env.AEP_API_KEY! },
  })
  return Response.json(await resp.json(), { status: resp.status })
}
