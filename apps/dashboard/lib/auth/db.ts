/**
 * Read-only Postgres pool for login auth against the neuroenterprise DB.
 *
 * This is the ONLY database connection in the dashboard. It exists solely to
 * authenticate users against the `app_user` table and is never used for the
 * platform's metrics/BFF paths (those proxy to backend services).
 *
 * Connection string comes from NEURO_DATABASE_URL (apps/dashboard/.env.local,
 * gitignored). SSL is required by Azure Postgres; certificate verification is
 * relaxed to tolerate the corporate (Zscaler) TLS-inspection CA, mirroring the
 * truststore-with-fallback pattern the Python services use.
 */
import { Pool } from 'pg'

let pool: Pool | null = null

export function getAuthPool(): Pool {
  if (pool) return pool

  const connectionString = process.env.NEURO_DATABASE_URL?.trim()
  if (!connectionString) {
    throw new Error('NEURO_DATABASE_URL is not set — login auth is unconfigured')
  }

  pool = new Pool({
    connectionString,
    // Azure requires SSL. rejectUnauthorized:false tolerates the corporate
    // TLS-inspection CA on dev machines (same tradeoff as the services' truststore fallback).
    ssl: { rejectUnauthorized: false },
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
