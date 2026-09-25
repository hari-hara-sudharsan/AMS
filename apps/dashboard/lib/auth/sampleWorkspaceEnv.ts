/** Edge-safe sample workspace flags (no Node-only imports). */

function normalizeEnvValue(value: string | undefined): string {
  if (!value) return ''
  return value.trim().replace(/^['"]|['"]$/g, '').toLowerCase()
}

export function parseSampleWorkspaceFlag(value: string | undefined): boolean {
  const v = normalizeEnvValue(value)
  return v === 'true' || v === '1' || v === 'yes' || v === 'on'
}

export function isSampleWorkspaceEnvEnabled(): boolean {
  if (parseSampleWorkspaceFlag(process.env.AMS_SAMPLE_WORKSPACE)) return true
  if (parseSampleWorkspaceFlag(process.env.NEXT_PUBLIC_AMS_DEMO_MODE)) return true
  return false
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
