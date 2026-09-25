import type { NextRequest } from 'next/server'

export interface SessionCookieWriteOptions {
  httpOnly: true
  secure: boolean
  sameSite: 'lax'
  path: '/'
  maxAge: number
}

/** Session cookies must not use Secure on plain HTTP (common on Windows local dev). */
export function resolveSessionCookieSecure(protocol: string): boolean {
  const normalized = protocol.replace(':', '').toLowerCase()
  return normalized === 'https'
}

export function sessionCookieSecureFromRequest(request: NextRequest): boolean {
  try {
    const url = new URL(request.url)
    return resolveSessionCookieSecure(url.protocol)
  } catch {
    return false
  }
}

export function sessionCookieOptions(
  request: NextRequest,
  maxAge: number,
): SessionCookieWriteOptions {
  return {
    httpOnly: true,
    secure: sessionCookieSecureFromRequest(request),
    sameSite: 'lax',
    path: '/',
    maxAge,
  }
}

export function sessionCookieOptionsFromProtocol(
  protocol: string,
  maxAge: number,
): SessionCookieWriteOptions {
  return {
    httpOnly: true,
    secure: resolveSessionCookieSecure(protocol),
    sameSite: 'lax',
    path: '/',
    maxAge,
  }
}
