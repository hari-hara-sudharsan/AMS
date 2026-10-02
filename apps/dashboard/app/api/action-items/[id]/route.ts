import { type NextRequest } from 'next/server'
import { shouldUseSampleWorkspaceAuth } from '@/lib/auth/sampleWorkspaceEnv'
import { getSampleWorkspaceActionItemById } from '@/lib/sampleWorkspaceActionItems'
import { proxyFetch, serviceBase } from '../../_proxy'

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params
  const sp = request.nextUrl.searchParams
  const projectId = sp.get('project_id') ?? ''

  const base = serviceBase('AIE_SERVICE_URL')
  const url = new URL(`/action-items/${id}`, base)
  if (projectId) url.searchParams.set('project_id', projectId)

  const resp = await proxyFetch(url.toString())
  if (resp.ok) return resp

  if (shouldUseSampleWorkspaceAuth()) {
    const item = getSampleWorkspaceActionItemById(id, projectId)
    if (item) {
      return Response.json({
        ...item,
        rationale:
          (item.scope as { rationale?: string }).rationale ??
          'Illustrative optimization from the sample workspace portfolio.',
        required_score_name: item.quality_risk === 'eval_required' ? `aep-eval-${id}` : null,
      })
    }
  }

  return Response.json({ error: 'Not found' }, { status: resp.status === 404 ? 404 : 503 })
}
