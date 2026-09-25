import { isSampleWorkspaceEnvEnabled } from '@/lib/demo/sampleWorkspace'

export async function GET() {
  return Response.json({
    enabled: isSampleWorkspaceEnvEnabled(),
    label: 'Sample workspace · Illustrative enterprise portfolio',
  })
}
