/** Edge-safe sample workspace flags (no Node-only imports). */

export function parseSampleWorkspaceFlag(value: string | undefined): boolean {
  const v = value?.trim().toLowerCase()
  return v === 'true' || v === '1' || v === 'yes' || v === 'on'
}

export function isSampleWorkspaceEnvEnabled(): boolean {
  return parseSampleWorkspaceFlag(process.env.AMS_SAMPLE_WORKSPACE)
}

/**
 * Sample login when explicitly enabled, or when no auth database is configured
 * (native Windows / presentation setups without Postgres).
 */
export function shouldUseSampleWorkspaceAuth(): boolean {
  if (isSampleWorkspaceEnvEnabled()) return true
  const db = process.env.NEURO_DATABASE_URL?.trim()
  if (!db && process.env.NODE_ENV !== 'production') return true
  return false
}
