/** Shared sample-workspace detection (server + build-time flags). */
export function isSampleWorkspaceEnvEnabled(): boolean {
  return (
    process.env.AMS_SAMPLE_WORKSPACE === 'true' ||
    process.env.NEXT_PUBLIC_AMS_DEMO_MODE === 'true'
  )
}
