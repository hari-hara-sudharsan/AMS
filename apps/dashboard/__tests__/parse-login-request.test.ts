// @vitest-environment node
import { describe, it, expect } from 'vitest'
import { NextRequest } from 'next/server'
import { parseLoginRequest } from '../lib/auth/parseLoginRequest'

describe('parseLoginRequest', () => {
  it('parses application/x-www-form-urlencoded bodies', async () => {
    const body = new URLSearchParams({
      email: 'admin@example.com',
      password: 'ams-demo-2026',
      redirect: 'true',
      next: '/overview',
    })
    const req = new NextRequest('http://localhost:3000/api/auth/login', {
      method: 'POST',
      body: body.toString(),
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
    })
    const parsed = await parseLoginRequest(req)
    expect(parsed.email).toBe('admin@example.com')
    expect(parsed.password).toBe('ams-demo-2026')
    expect(parsed.redirectAfterLogin).toBe(true)
    expect(parsed.nextRaw).toBe('/overview')
  })
})
