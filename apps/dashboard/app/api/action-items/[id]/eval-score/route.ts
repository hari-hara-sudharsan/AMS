import { type NextRequest } from 'next/server'

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params
  const base = process.env.ACTION_ITEM_ENGINE_URL ?? 'http://localhost:8002'
  const project_id = request.nextUrl.searchParams.get('project_id') ?? ''

  // Fetch the action item detail which includes quality_risk
  const detailUrl = new URL(`/action-items/${id}`, base)
  if (project_id) detailUrl.searchParams.set('project_id', project_id)

  try {
    const detailResp = await fetch(detailUrl.toString(), { cache: 'no-store' })
    if (!detailResp.ok) {
      return Response.json({ eval_score: null, threshold: null }, { status: 200 })
    }
    const detail = await detailResp.json()

    if (detail.quality_risk === 'none') {
      return Response.json({ eval_score: null, threshold: null })
    }

    // Fetch eval score from Langfuse via AIE proxy
    const scoreUrl = new URL('/action-items/eval-check', base)
    scoreUrl.searchParams.set('action_item_id', id)
    const scoreResp = await fetch(scoreUrl.toString(), { cache: 'no-store' })
    if (!scoreResp.ok) {
      return Response.json({ eval_score: null, threshold: null })
    }
    return Response.json(await scoreResp.json())
  } catch {
    return Response.json({ eval_score: null, threshold: null })
  }
}
