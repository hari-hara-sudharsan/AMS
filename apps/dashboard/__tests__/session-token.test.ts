// @vitest-environment node
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { middleware } from '../middleware'
import {
  SAMPLE_WORKSPACE_SESSION_SECRET,
  createSessionToken,
  resolveSessionSecretForSigning,
  resolveSessionSecretsForVerification,
  verifySessionToken,
  SESSION_COOKIE,
} from '../lib/auth/session'

describe('session token (HMAC)', () => {
  const snapshot = { ...process.env }

  afterEach(() => {
    vi.useRealTimers()
    for (const key of Object.keys(process.env)) {
      if (!(key in snapshot)) delete process.env[key as keyof NodeJS.ProcessEnv]
    }
    Object.assign(process.env, snapshot)
  })

  it('createSessionToken followed by verifySessionToken succeeds', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    const token = await createSessionToken({
      sub: 'user-1',
      email: 'admin@example.com',
      admin: true,
    })
    const session = await verifySessionToken(token)
    expect(session?.email).toBe('admin@example.com')
    expect(session?.sub).toBe('user-1')
  })

  it('rejects tampered payload', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    const token = await createSessionToken({
      sub: 'user-1',
      email: 'admin@example.com',
      admin: true,
    })
    const [payload, sig] = token.split('.')
    const tampered = `${payload.slice(0, -1)}x.${sig}`
    expect(await verifySessionToken(tampered)).toBeNull()
  })

  it('rejects expired sessions', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-01-01T12:00:00Z'))
    const token = await createSessionToken({
      sub: 'user-1',
      email: 'admin@example.com',
      admin: true,
    })
    vi.setSystemTime(new Date('2026-01-01T21:01:00Z'))
    expect(await verifySessionToken(token)).toBeNull()
  })

  it('uses sample secret only when AMS_SAMPLE_WORKSPACE is true', () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    expect(resolveSessionSecretForSigning()).toBe(SAMPLE_WORKSPACE_SESSION_SECRET)
    expect(resolveSessionSecretsForVerification()).toContain(SAMPLE_WORKSPACE_SESSION_SECRET)

    process.env.AMS_SAMPLE_WORKSPACE = 'false'
    delete process.env.AUTH_SESSION_SECRET
    process.env.NODE_ENV = 'test'
    expect(resolveSessionSecretForSigning()).not.toBe(SAMPLE_WORKSPACE_SESSION_SECRET)
    expect(resolveSessionSecretsForVerification()).toContain(SAMPLE_WORKSPACE_SESSION_SECRET)

    process.env.NODE_ENV = 'production'
    process.env.AUTH_SESSION_SECRET = 'prod-secret'
    expect(resolveSessionSecretsForVerification()).not.toContain(SAMPLE_WORKSPACE_SESSION_SECRET)

    delete process.env.AUTH_SESSION_SECRET
    expect(resolveSessionSecretsForVerification()).toContain(SAMPLE_WORKSPACE_SESSION_SECRET)
  })

  it('requires AUTH_SESSION_SECRET in production when sample workspace is off', () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'false'
    delete process.env.AUTH_SESSION_SECRET
    process.env.NODE_ENV = 'production'
    expect(() => resolveSessionSecretForSigning()).toThrow(/AUTH_SESSION_SECRET/)
  })

  it('middleware accepts a sample-workspace session cookie for /overview', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    process.env.NODE_ENV = 'development'
    const token = await createSessionToken({
      sub: 'b1000001-0000-4000-8000-000000000099',
      email: 'admin@example.com',
      admin: true,
    })
    const req = new NextRequest('http://localhost:3000/overview', {
      headers: { cookie: `${SESSION_COOKIE}=${token}` },
    })
    const res = await middleware(req)
    expect(res.status).toBe(200)
    expect(res.headers.get('location')).toBeNull()
  })
})
