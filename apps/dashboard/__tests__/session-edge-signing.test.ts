// @vitest-environment node
import { describe, it, expect, afterEach } from 'vitest'
import { NextRequest } from 'next/server'
import { middleware } from '../middleware'
import {
  SAMPLE_AUTH_USER_ID,
  createSessionToken,
  resolveSessionSecretForSigning,
  SESSION_COOKIE,
} from '../lib/auth/session'

describe('sample session signing for Edge middleware', () => {
  const snapshot = { ...process.env }

  afterEach(() => {
    Object.assign(process.env, snapshot)
  })

  it('signs demo user with illustrative secret even when AUTH_SESSION_SECRET is set', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'false'
    process.env.NEURO_DATABASE_URL = 'postgresql://local/test'
    process.env.AUTH_SESSION_SECRET = 'operator-secret-not-on-edge'

    expect(resolveSessionSecretForSigning(SAMPLE_AUTH_USER_ID)).toBe(
      'ams-sample-workspace-illustrative-session-hmac-v1',
    )

    const token = await createSessionToken({
      sub: SAMPLE_AUTH_USER_ID,
      email: 'admin@example.com',
      admin: true,
    })

    delete process.env.AUTH_SESSION_SECRET
    const res = await middleware(
      new NextRequest('http://localhost:3000/overview', {
        headers: { cookie: `${SESSION_COOKIE}=${token}` },
      }),
    )
    expect(res.status).toBe(200)
    expect(res.headers.get('location')).toBeNull()
  })
})
