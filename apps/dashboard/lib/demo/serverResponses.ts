import type { NextRequest } from 'next/server'
import { buildOverviewV2 } from './responses'
import { getPreviewProjectsResponse } from './store'

export function sampleOverviewV2FromRequest(request: NextRequest) {
  const sp = request.nextUrl.searchParams
  return buildOverviewV2({
    project: sp.get('project') ?? '',
    feature: '',
    from: sp.get('from') ?? undefined,
    to: sp.get('to') ?? undefined,
    window: sp.get('window') ?? undefined,
  })
}

export function sampleProjectsResponse() {
  return getPreviewProjectsResponse()
}
