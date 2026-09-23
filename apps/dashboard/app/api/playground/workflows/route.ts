import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

/** GET /api/playground/workflows — list all saved playground workflows. */
export async function GET() {
  const url = new URL('/playground/workflows', serviceBase('CONTROL_PLANE_URL'))
  return proxyFetch(url.toString())
}

/** POST /api/playground/workflows — create or update (upsert) a workflow. */
export async function POST(request: NextRequest) {
  const body = await request.text()
  const url = new URL('/playground/workflows', serviceBase('CONTROL_PLANE_URL'))
  return proxyFetch(url.toString(), {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body,
  })
}
