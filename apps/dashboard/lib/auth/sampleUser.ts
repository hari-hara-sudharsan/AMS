/**
 * Deterministic local sign-in for native sample workspace presentation.
 * Active only when AMS_SAMPLE_WORKSPACE=true — never used in production DB auth.
 *
 * Credentials align with scripts/seed_local_auth_user.sql (admin@example.com).
 * Password defaults to the documented seed example; override with
 * AMS_SAMPLE_WORKSPACE_PASSWORD in .env.local (not committed).
 */
import { timingSafeEqual } from 'node:crypto'
import type { AuthUser } from './users'

/** Stable UUID for the illustrative admin session (not a real DB row). */
export const SAMPLE_AUTH_USER_ID = 'b1000001-0000-4000-8000-000000000099'

/** Same login identifier as local seed script. */
export const SAMPLE_AUTH_EMAIL = 'admin@example.com'

/** Documented in scripts/seed_local_auth_user.sql usage example. */
const DEFAULT_SAMPLE_PASSWORD = 'choose-a-password'

export function isSampleWorkspaceAuthEnabled(): boolean {
  return process.env.AMS_SAMPLE_WORKSPACE === 'true'
}

function samplePassword(): string {
  const fromEnv = process.env.AMS_SAMPLE_WORKSPACE_PASSWORD?.trim()
  return fromEnv || DEFAULT_SAMPLE_PASSWORD
}

function safeEqual(a: string, b: string): boolean {
  const enc = new TextEncoder()
  const ab = enc.encode(a)
  const bb = enc.encode(b)
  if (ab.length !== bb.length) return false
  return timingSafeEqual(ab, bb)
}

/**
 * Validates sample-workspace credentials without PostgreSQL.
 * Returns null on any failure (same contract as verifyCredentials).
 */
export async function verifySampleCredentials(
  email: string,
  password: string,
): Promise<AuthUser | null> {
  const normalizedEmail = email.trim().toLowerCase()
  const expectedEmail = SAMPLE_AUTH_EMAIL.toLowerCase()

  if (!safeEqual(normalizedEmail, expectedEmail)) {
    // Blunt timing differences vs wrong-password path.
    safeEqual(password, samplePassword())
    return null
  }

  if (!safeEqual(password, samplePassword())) {
    return null
  }

  return {
    userId: SAMPLE_AUTH_USER_ID,
    email: SAMPLE_AUTH_EMAIL,
    isSuperAdmin: true,
  }
}
