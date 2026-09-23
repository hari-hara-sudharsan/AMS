/**
 * Read-only Postgres pool for login auth against the neuroenterprise DB.
 *
 * This is the ONLY database connection in the dashboard. It exists solely to
 * authenticate users against the `app_user` table and is never used for the
 * platform's metrics/BFF paths (those proxy to backend services).
 *
 * Connection string comes from NEURO_DATABASE_URL (apps/dashboard/.env.local,
 * gitignored). Managed PostgreSQL providers typically require SSL, so SSL is on
 * by default with certificate verification relaxed to tolerate a corporate
 * (Zscaler) TLS-inspection CA — mirroring the truststore-with-fallback pattern
 * the Python services use. A plain local PostgreSQL (e.g. the docker-compose
 * `postgres` service) has no SSL; opt out with `?sslmode=disable` in the URL.
 */
import { Pool } from 'pg'

let pool: Pool | null = null

function sslOptionFor(connectionString: string): false | { rejectUnauthorized: boolean } {
  try {
    const params = new URL(connectionString).searchParams
    const sslmode = params.get('sslmode')
    const ssl = params.get('ssl')
    if (sslmode === 'disable' || ssl === 'false' || ssl === '0') return false
  } catch {
    // Unparseable URL: fall through to the SSL default and let pg report the real error.
  }
  return { rejectUnauthorized: false }
}

export function getAuthPool(): Pool {
  if (pool) return pool

  const connectionString = process.env.NEURO_DATABASE_URL?.trim()
  if (!connectionString) {
    throw new Error('NEURO_DATABASE_URL is not set — login auth is unconfigured')
  }

  pool = new Pool({
    connectionString,
    // rejectUnauthorized:false tolerates the corporate TLS-inspection CA on dev
    // machines (same tradeoff as the services' truststore fallback).
    ssl: sslOptionFor(connectionString),
    max: 3,
    idleTimeoutMillis: 30_000,
    connectionTimeoutMillis: 10_000,
    application_name: 'aep-dashboard-auth',
  })

  pool.on('error', (err) => {
    console.error('[auth] idle pg client error', err.message)
  })

  return pool
}
