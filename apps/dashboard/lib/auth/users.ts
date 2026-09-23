/**
 * User lookup + password verification against the neuroenterprise `app_user` table.
 *
 * Discovered schema (public.app_user):
 *   user_id        uuid PK
 *   email          varchar(255)  — login identifier (case-insensitive match)
 *   password_hash  varchar(255)  — bcrypt ($2b$12$...)
 *   is_super_admin boolean       — role flag
 *   is_active      boolean       — must be true to sign in
 *   created_at     timestamptz
 *
 * Node-only module (uses pg + bcryptjs). Import solely from API routes running
 * on the Node.js runtime — never from middleware (Edge).
 */
import bcrypt from 'bcryptjs'
import { getAuthPool } from './db'

export interface AuthUser {
  userId: string
  email: string
  isSuperAdmin: boolean
}

/** Table name is operator-controlled (env), never user input. Allow only a
 *  safe identifier (optionally schema-qualified) to avoid any injection. */
function safeTable(): string {
  const raw = (process.env.NEURO_USERS_TABLE || 'app_user').trim()
  if (!/^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$/.test(raw)) {
    throw new Error(`Unsafe NEURO_USERS_TABLE value: ${raw}`)
  }
  return raw
}

/**
 * Returns the authenticated user on success, or null on any auth failure
 * (unknown email, inactive account, or wrong password). Callers must not leak
 * which of these failed.
 */
export async function verifyCredentials(
  email: string,
  password: string,
): Promise<AuthUser | null> {
  const pool = getAuthPool()
  const table = safeTable()

  const result = await pool.query(
    `SELECT user_id, email, password_hash, is_super_admin, is_active
       FROM ${table}
      WHERE lower(email) = lower($1)
      LIMIT 1`,
    [email],
  )

  if (result.rowCount === 0) {
    // Still run a bcrypt compare against a dummy hash to blunt user-enumeration
    // timing differences between "no such user" and "wrong password".
    await bcrypt.compare(password, '$2b$12$0000000000000000000000000000000000000000000000000000')
    return null
  }

  const row = result.rows[0] as {
    user_id: string
    email: string
    password_hash: string
    is_super_admin: boolean
    is_active: boolean
  }

  if (!row.is_active) return null

  const ok = await bcrypt.compare(password, row.password_hash)
  if (!ok) return null

  return {
    userId: row.user_id,
    email: row.email,
    isSuperAdmin: row.is_super_admin,
  }
}
