export async function POST(
  request: Request,
  { params }: { params: Promise<{ project_id: string }> },
) {
  const { project_id } = await params
  const body = await request.json()
  const base = process.env.CONTROL_PLANE_URL ?? 'http://localhost:8003'
  const resp = await fetch(`${base}/projects/${project_id}/virtual-keys`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return Response.json(await resp.json(), { status: resp.status })
}
