import { type NextRequest } from 'next/server'

export async function POST(request: NextRequest) {
  const body = await request.json()
  const base = process.env.CONTROL_PLANE_URL ?? 'http://localhost:8003'
  const resp = await fetch(`${base}/compression/toggle`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return Response.json(await resp.json(), { status: resp.status })
}
