export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params  // REQUIRED: params is a Promise in Next.js 15
  const sp = new URL(request.url).searchParams
  const projectId = sp.get('project_id') ?? ''

  // Forward optional payload overrides (e.g. user-edited max_budget for runaway_risk)
  let body: string | undefined
  let contentType: string | undefined
  const text = await request.text().catch(() => '')
  if (text) {
    body = text
    contentType = 'application/json'
  }

  const aieUrl = process.env.AIE_SERVICE_URL ?? 'http://localhost:8002'
  const url = `${aieUrl}/action-items/${id}/apply`
  const urlWithParams = projectId ? `${url}?project_id=${projectId}` : url

  const resp = await fetch(urlWithParams, {
    method: 'POST',
    headers: {
      'X-AEP-API-Key': process.env.AEP_API_KEY!,
      ...(contentType ? { 'Content-Type': contentType } : {}),
    },
    ...(body ? { body } : {}),
  })
  // Pass through the status — HTTP 422 from eval gate must reach client
  return Response.json(await resp.json(), { status: resp.status })
}
