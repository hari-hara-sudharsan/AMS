import { serviceBase } from '../../_proxy'

export async function GET() {
  const base = serviceBase('ACTION_ITEM_ENGINE_URL')
  const url = new URL('/scheduler/status', base)

  try {
    const resp = await fetch(url.toString(), { cache: 'no-store' })
    return Response.json(await resp.json(), { status: resp.status })
  } catch {
    return Response.json({ last_run_at: null, next_run_at: null, last_item_count: null, last_error: null }, { status: 200 })
  }
}
