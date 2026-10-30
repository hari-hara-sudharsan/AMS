/** Edge-safe simulation mode flags (no Node-only imports). */

function normalizeEnvValue(value: string | undefined): string {
  if (!value) return ''
  return value.trim().replace(/^['"]|['"]$/g, '').toLowerCase()
}

function parseTruthy(value: string | undefined): boolean {
  const v = normalizeEnvValue(value)
  return v === 'true' || v === '1' || v === 'yes' || v === 'on'
}

/** When true, dashboard /api routes serve deterministic mock data (simulation). */
export function isSimulationMode(): boolean {
  if (parseTruthy(process.env.AMS_SIMULATION_MODE)) return true
  if (parseTruthy(process.env.NEXT_PUBLIC_AMS_SIMULATION_MODE)) return true
  return false
}
