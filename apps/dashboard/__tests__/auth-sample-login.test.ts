// @vitest-environment node
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { NextRequest } from 'next/server'
import {
  SAMPLE_AUTH_EMAIL,
  SAMPLE_AUTH_USER_ID,
  isSampleWorkspaceAuthEnabled,
  verifySampleCredentials,
} from '../lib/auth/sampleUser'
import { POST } from '../app/api/auth/login/route'
import { middleware } from '../middleware'
import {
  createSessionToken,
  SAMPLE_WORKSPACE_SESSION_SECRET,
  SESSION_COOKIE,
  resolveSessionSecretForSigning,
  verifySessionToken,
} from '../lib/auth/session'

describe('sample workspace authentication', () => {
  const snapshot = { ...process.env }

  beforeEach(() => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    delete process.env.AMS_SAMPLE_WORKSPACE_PASSWORD
  })

  afterEach(() => {
    for (const key of Object.keys(process.env)) {
      if (!(key in snapshot)) delete process.env[key as keyof NodeJS.ProcessEnv]
    }
    Object.assign(process.env, snapshot)
  })

  it('enables sample auth flag when AMS_SAMPLE_WORKSPACE is truthy', () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    expect(isSampleWorkspaceAuthEnabled()).toBe(true)
    process.env.AMS_SAMPLE_WORKSPACE = '1'
    expect(isSampleWorkspaceAuthEnabled()).toBe(true)
    process.env.AMS_SAMPLE_WORKSPACE = 'false'
    expect(isSampleWorkspaceAuthEnabled()).toBe(false)
    delete process.env.AMS_SAMPLE_WORKSPACE
    process.env.NEXT_PUBLIC_AMS_DEMO_MODE = 'true'
    expect(isSampleWorkspaceAuthEnabled()).toBe(true)
  })

  it('accepts valid sample credentials without NEURO_DATABASE_URL', async () => {
    delete process.env.NEURO_DATABASE_URL
    const user = await verifySampleCredentials(SAMPLE_AUTH_EMAIL, 'choose-a-password')
    expect(user).toEqual({
      userId: SAMPLE_AUTH_USER_ID,
      email: SAMPLE_AUTH_EMAIL,
      isSuperAdmin: true,
    })
  })

  it('rejects invalid sample credentials', async () => {
    expect(await verifySampleCredentials(SAMPLE_AUTH_EMAIL, 'wrong-password')).toBeNull()
    expect(await verifySampleCredentials('other@example.com', 'choose-a-password')).toBeNull()
  })

  it('creates a compatible session token for sample users', async () => {
    const user = await verifySampleCredentials(SAMPLE_AUTH_EMAIL, 'choose-a-password')
    expect(user).not.toBeNull()
    const token = await createSessionToken({
      sub: user!.userId,
      email: user!.email,
      admin: user!.isSuperAdmin,
    })
    const session = await verifySessionToken(token)
    expect(session?.email).toBe(SAMPLE_AUTH_EMAIL)
    expect(session?.sub).toBe(SAMPLE_AUTH_USER_ID)
    expect(session?.admin).toBe(true)
  })

  it('login route sets session cookie in sample mode without database', async () => {
    delete process.env.NEURO_DATABASE_URL
    expect(resolveSessionSecretForSigning()).toBe(SAMPLE_WORKSPACE_SESSION_SECRET)
    const req = new NextRequest('http://localhost:3000/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email: SAMPLE_AUTH_EMAIL, password: 'choose-a-password' }),
      headers: { 'content-type': 'application/json' },
    })
    const res = await POST(req)
    expect(res.status).toBe(200)
    const cookie = res.cookies.get(SESSION_COOKIE)?.value
    expect(cookie).toBeTruthy()
    const session = await verifySessionToken(cookie)
    expect(session?.email).toBe(SAMPLE_AUTH_EMAIL)
    expect(session?.sub).toBe(SAMPLE_AUTH_USER_ID)
  })

  it('sample login cookie passes middleware for /overview', async () => {
    delete process.env.NEURO_DATABASE_URL
    const loginRes = await POST(
      new NextRequest('http://localhost:3000/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: SAMPLE_AUTH_EMAIL, password: 'choose-a-password' }),
        headers: { 'content-type': 'application/json' },
      }),
    )
    const token = loginRes.cookies.get(SESSION_COOKIE)?.value
    expect(token).toBeTruthy()
    const overviewRes = await middleware(
      new NextRequest('http://localhost:3000/overview', {
        headers: { cookie: `${SESSION_COOKIE}=${token}` },
      }),
    )
    expect(overviewRes.status).toBe(200)
    expect(overviewRes.headers.get('location')).toBeNull()
  })

  it('login route returns 401 for bad password in sample mode', async () => {
    const req = new NextRequest('http://localhost:3000/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email: SAMPLE_AUTH_EMAIL, password: 'not-the-password' }),
      headers: { 'content-type': 'application/json' },
    })
    const res = await POST(req)
    expect(res.status).toBe(401)
  })

  it('production mode still requires database configuration', async () => {
    process.env.AMS_SAMPLE_WORKSPACE = 'false'
    process.env.NODE_ENV = 'production'
    delete process.env.NEURO_DATABASE_URL
    const req = new NextRequest('http://localhost:3000/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email: 'other@example.com', password: 'choose-a-password' }),
      headers: { 'content-type': 'application/json' },
    })
    const res = await POST(req)
    expect(res.status).toBe(503)
  })
})
