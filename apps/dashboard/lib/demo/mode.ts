import { isSampleWorkspaceEnvEnabled } from './sampleWorkspace'

let runtimeSampleWorkspace: boolean | null = null

/** Set after `/api/sample-workspace/status` resolves (client only). */
export function setRuntimeSampleWorkspace(enabled: boolean): void {
  runtimeSampleWorkspace = enabled
}

export function getRuntimeSampleWorkspace(): boolean | null {
  return runtimeSampleWorkspace
}

/** Build-time flag inlined by Next.js (undefined when unset at build). */
export function isSampleWorkspaceBuildFlag(): boolean {
  return process.env.NEXT_PUBLIC_AMS_DEMO_MODE === 'true'
}

/** Client-only preview / synthetic portfolio mode. */
export function isAmsPreviewMode(): boolean {
  if (isSampleWorkspaceBuildFlag()) return true
  if (typeof window !== 'undefined' && runtimeSampleWorkspace === true) return true
  return false
}

/** True once we know whether sample workspace is active (skip blocking when build flag is set). */
export function isSampleWorkspaceBootstrapComplete(): boolean {
  if (isSampleWorkspaceBuildFlag()) return true
  if (typeof window === 'undefined') return true
  return runtimeSampleWorkspace !== null
}

export { isSampleWorkspaceEnvEnabled as isServerSampleWorkspaceEnabled }
