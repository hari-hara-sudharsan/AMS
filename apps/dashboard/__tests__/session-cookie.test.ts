// @vitest-environment node
import { describe, it, expect } from 'vitest'
import { NextRequest } from 'next/server'
import {
  resolveSessionCookieSecure,
  sessionCookieSecureFromRequest,
} from '../lib/auth/sessionCookie'

describe('session cookie Secure flag', () => {
  it('is false for http localhost even when NODE_ENV is production', () => {
    const prev = process.env.NODE_ENV
    process.env.NODE_ENV = 'production'
    expect(
      sessionCookieSecureFromRequest(new NextRequest('http://localhost:3000/api/auth/login')),
    ).toBe(false)
    process.env.NODE_ENV = prev
  })

  it('is true only for https', () => {
    expect(resolveSessionCookieSecure('http')).toBe(false)
    expect(resolveSessionCookieSecure('https')).toBe(true)
    expect(
      sessionCookieSecureFromRequest(new NextRequest('https://app.example.com/overview')),
    ).toBe(true)
  })
})
