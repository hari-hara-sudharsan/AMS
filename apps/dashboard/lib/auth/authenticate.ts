/**
 * Login credential check — sample workspace first for the demo admin email so
 * local presentation works even when NEURO_DATABASE_URL is set but Postgres is down.
 */
import type { AuthUser } from './users'
import { verifyCredentials } from './users'
import { SAMPLE_AUTH_EMAIL, verifySampleCredentials } from './sampleUser'
import { shouldUseSampleWorkspaceAuth } from './sampleWorkspaceEnv'

export async function authenticateLogin(
  email: string,
  password: string,
): Promise<AuthUser | null> {
  const normalizedEmail = email.trim().toLowerCase()
  const isDemoAdmin = normalizedEmail === SAMPLE_AUTH_EMAIL.toLowerCase()
  const preferSample = shouldUseSampleWorkspaceAuth() || isDemoAdmin

  if (preferSample) {
    const sample = await verifySampleCredentials(email, password)
    if (sample) return sample
    if (shouldUseSampleWorkspaceAuth()) return null
  }

  try {
    return await verifyCredentials(email, password)
  } catch (err) {
    if (isDemoAdmin) {
      return await verifySampleCredentials(email, password)
    }
    throw err
  }
}
