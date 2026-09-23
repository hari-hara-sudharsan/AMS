import { type NextRequest } from 'next/server'
import { proxyFetch, serviceBase } from '@/app/api/_proxy'

/**
 * GET /api/control-plane/projects/{project_id}/feature-settings
 *
 * Live cache/compression/model-override state for one project. Added so the
 * Settings -> Controls panel can show reality instead of hardcoded defaults.
 * Uses proxyFetch (strict) rather than proxyFetchSafe: a settings screen must
 * surface an error, never render a fabricated "everything off".
 */
export async function GET(
  _request: NextRequest,
  { params }: { params: Promise<{ project_id: string }> },
) {
  const { project_id } = await params
  const url = new URL(
    `/projects/${encodeURIComponent(project_id)}/feature-settings`,
    serviceBase('CONTROL_PLANE_URL'),
  )
  return proxyFetch(url.toString())
}
