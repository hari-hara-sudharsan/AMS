/**
 * Deterministic local sign-in for native sample workspace presentation.
 * Active only when AMS_SAMPLE_WORKSPACE=true — never used in production DB auth.
 */
import { timingSafeEqual } from 'node:crypto'
import type { AuthUser } from './users'
import { isSampleWorkspaceEnvEnabled } from './sampleWorkspaceEnv'

/** Stable UUID for the illustrative admin session (not a real DB row). */
export const SAMPLE_AUTH_USER_ID = 'b1000001-0000-4000-8000-000000000099'

/** Same login identifier as local seed script. */
export const SAMPLE_AUTH_EMAIL = 'admin@example.com'

/** Documented in scripts/seed_local_auth_user.sql usage example. */
const DEFAULT_SAMPLE_PASSWORD = 'choose-a-password'

/** Common native presentation password (overridable via env). */
const PRESENTATION_SAMPLE_PASSWORD = 'ams-demo-2026'

export function isSampleWorkspaceAuthEnabled(): boolean {
  return isSampleWorkspaceEnvEnabled()
}

/** Passwords accepted for the single sample admin account (env + documented defaults). */
export function acceptedSamplePasswords(): string[] {
  const passwords = new Set<string>()
  const sampleEnv = process.env.AMS_SAMPLE_WORKSPACE_PASSWORD?.trim()
  const localDev = process.env.AMS_LOCAL_DEV_PASSWORD?.trim()
  if (sampleEnv) passwords.add(sampleEnv)
  if (localDev) passwords.add(localDev)
  passwords.add(PRESENTATION_SAMPLE_PASSWORD)
  passwords.add(DEFAULT_SAMPLE_PASSWORD)
  return [...passwords]
}

function safeEqual(a: string, b: string): boolean {
  const enc = new TextEncoder()
  const ab = enc.encode(a)
  const bb = enc.encode(b)
  if (ab.length !== bb.length) return false
  return timingSafeEqual(ab, bb)
}

function passwordMatchesSample(input: string): boolean {
  for (const candidate of acceptedSamplePasswords()) {
    if (safeEqual(input, candidate)) return true
  }
  return false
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
    passwordMatchesSample(password)
    return null
  }

  if (!passwordMatchesSample(password)) {
    return null
  }

  return {
    userId: SAMPLE_AUTH_USER_ID,
    email: SAMPLE_AUTH_EMAIL,
    isSuperAdmin: true,
  }
}
