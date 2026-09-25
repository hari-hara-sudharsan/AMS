import { describe, it, expect, afterEach } from 'vitest'
import { acceptedSamplePasswords, verifySampleCredentials, SAMPLE_AUTH_EMAIL } from '../lib/auth/sampleUser'

describe('sample user passwords', () => {
  const snapshot = { ...process.env }

  afterEach(() => {
    Object.assign(process.env, snapshot)
  })

  it('accepts AMS_LOCAL_DEV_PASSWORD and presentation password', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    process.env.AMS_LOCAL_DEV_PASSWORD = 'ams-local-21fc1fa8'
    expect(acceptedSamplePasswords()).toContain('ams-local-21fc1fa8')
    expect(acceptedSamplePasswords()).toContain('ams-demo-2026')

    expect(await verifySampleCredentials(SAMPLE_AUTH_EMAIL, 'ams-local-21fc1fa8')).not.toBeNull()
    expect(await verifySampleCredentials(SAMPLE_AUTH_EMAIL, 'ams-demo-2026')).not.toBeNull()
  })
})
