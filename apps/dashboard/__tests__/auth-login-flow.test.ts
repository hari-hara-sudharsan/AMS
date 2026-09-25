// @vitest-environment node
import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { NextRequest } from 'next/server'
import { POST } from '../app/api/auth/login/route'
import { middleware } from '../middleware'
import { SAMPLE_AUTH_EMAIL } from '../lib/auth/sampleUser'
import { SESSION_COOKIE } from '../lib/auth/session'

describe('login → session → protected route', () => {
  const snapshot = { ...process.env }

  beforeEach(() => {
    process.env.AMS_SAMPLE_WORKSPACE = 'true'
    process.env.AMS_SAMPLE_WORKSPACE_PASSWORD = 'ams-demo-2026'
    delete process.env.NEURO_DATABASE_URL
    process.env.NODE_ENV = 'development'
  })

  afterEach(() => {
    for (const key of Object.keys(process.env)) {
      if (!(key in snapshot)) delete process.env[key as keyof NodeJS.ProcessEnv]
    }
    Object.assign(process.env, snapshot)
  })

  it('middleware does not block /overview (page auth is in Server layouts)', async () => {
    const overviewRes = await middleware(
      new NextRequest('http://localhost:3000/overview', {
        headers: { cookie: '' },
      }),
    )
    expect(overviewRes.status).toBe(200)
    expect(overviewRes.headers.get('location')).toBeNull()
  })

  it('sample login cookie is accepted when Edge middleware lacks AMS_SAMPLE_WORKSPACE env', async () => {
    const loginRes = await POST(
      new NextRequest('http://localhost:3000/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: SAMPLE_AUTH_EMAIL, password: 'ams-demo-2026' }),
        headers: { 'content-type': 'application/json' },
      }),
    )
    const token = loginRes.cookies.get(SESSION_COOKIE)?.value
    expect(token).toBeTruthy()

    delete process.env.AMS_SAMPLE_WORKSPACE
    const overviewRes = await middleware(
      new NextRequest('http://localhost:3000/overview', {
        headers: { cookie: `${SESSION_COOKIE}=${token}` },
      }),
    )
    expect(overviewRes.status).toBe(200)
    expect(overviewRes.headers.get('location')).toBeNull()
  })

  it('form POST login redirects to overview with session cookie', async () => {
    const body = new URLSearchParams({
      email: SAMPLE_AUTH_EMAIL,
      password: 'ams-demo-2026',
      next: '/overview',
      redirect: 'true',
    })
    const loginRes = await POST(
      new NextRequest('http://localhost:3000/api/auth/login', {
        method: 'POST',
        body: body.toString(),
        headers: {
          'content-type': 'application/x-www-form-urlencoded',
          host: 'localhost:3000',
        },
      }),
    )
    expect(loginRes.status).toBe(303)
    expect(loginRes.headers.get('location')).toContain('/overview')
    expect(loginRes.cookies.get(SESSION_COOKIE)?.value).toBeTruthy()
  })

  it('redirect login returns 303 with session cookie and safe Location', async () => {
    const loginRes = await POST(
      new NextRequest('http://localhost:3000/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: SAMPLE_AUTH_EMAIL,
          password: 'ams-demo-2026',
          next: '/overview',
          redirect: true,
        }),
        headers: { 'content-type': 'application/json', host: 'localhost:3000' },
      }),
    )
    expect(loginRes.status).toBe(303)
    expect(loginRes.headers.get('location')).toBe('http://localhost:3000/overview')
    expect(loginRes.cookies.get(SESSION_COOKIE)?.value).toBeTruthy()
  })

  it('sample login cookie is accepted by middleware for /overview', async () => {
    const loginRes = await POST(
      new NextRequest('http://localhost:3000/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: SAMPLE_AUTH_EMAIL, password: 'ams-demo-2026' }),
        headers: { 'content-type': 'application/json' },
      }),
    )
    expect(loginRes.status).toBe(200)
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
})
