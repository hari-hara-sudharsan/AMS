import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function POST(request: NextRequest) {
  const body = await request.json()
  const base = serviceBase('CONTROL_PLANE_URL')
  const url = new URL('/discovery/register', base)
  return proxyFetch(url.toString(), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-AEP-Master-Key': process.env.LITELLM_MASTER_KEY ?? '',
    },
    body: JSON.stringify(body),
  })
}
