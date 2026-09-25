/**
 * POST /api/auth/login — authenticate against the neuroenterprise `app_user`
 * table and set a signed HTTP-only session cookie.
 *
 * Accepts JSON (API/tests) or form POST (browser login form).
 */
import { type NextRequest, NextResponse } from 'next/server'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'
import { parseLoginRequest } from '@/lib/auth/parseLoginRequest'
import { verifySampleCredentials } from '@/lib/auth/sampleUser'
import { shouldUseSampleWorkspaceAuth } from '@/lib/auth/sampleWorkspaceEnv'
import { verifyCredentials } from '@/lib/auth/users'
import { createSessionToken, SESSION_COOKIE, SESSION_MAX_AGE } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function sessionCookieSecure(request: NextRequest): boolean {
  if (process.env.NODE_ENV !== 'production') return false
  const proto = request.headers.get('x-forwarded-proto')
  if (proto) return proto === 'https'
  const host = (request.headers.get('host') ?? '').toLowerCase()
  if (host.startsWith('localhost') || host.startsWith('127.0.0.1')) return false
  return true
}

function sessionCookieOptions(request: NextRequest) {
  return {
    httpOnly: true,
    secure: sessionCookieSecure(request),
    sameSite: 'lax' as const,
    path: '/',
    maxAge: SESSION_MAX_AGE,
  }
}

export async function POST(request: NextRequest) {
  let email = ''
  let password = ''
  let redirectAfterLogin = false
  let nextRaw: string | undefined
  try {
    const parsed = await parseLoginRequest(request)
    email = parsed.email
    password = parsed.password
    redirectAfterLogin = parsed.redirectAfterLogin
    nextRaw = parsed.nextRaw
  } catch {
    return NextResponse.json({ error: 'Invalid request body' }, { status: 400 })
  }

  if (!email || !password) {
    return NextResponse.json({ error: 'Email and password are required' }, { status: 400 })
  }

  let user
  try {
    user = shouldUseSampleWorkspaceAuth()
      ? await verifySampleCredentials(email, password)
      : await verifyCredentials(email, password)
  } catch (err) {
    const e = err as Error & { code?: string }
    console.error('[auth] login error:', e.message, e.code ? `code=${e.code}` : '')
    return NextResponse.json({ error: 'Authentication service unavailable' }, { status: 503 })
  }

  if (!user) {
    const isFormLogin = !(request.headers.get('content-type') ?? '').includes('application/json')
    if (isFormLogin) {
      const loginUrl = new URL('/login', request.url)
      loginUrl.searchParams.set('error', 'invalid')
      loginUrl.searchParams.set('next', resolveLoginNextPath(nextRaw))
      return NextResponse.redirect(loginUrl, 303)
    }
    return NextResponse.json({ error: 'Invalid email or password' }, { status: 401 })
  }

  const token = await createSessionToken({
    sub: user.userId,
    email: user.email,
    admin: user.isSuperAdmin,
  })

  const nextPath = resolveLoginNextPath(nextRaw)
  const shouldRedirect =
    redirectAfterLogin ||
    !(request.headers.get('content-type') ?? '').includes('application/json')

  if (shouldRedirect) {
    const response = NextResponse.redirect(new URL(nextPath, request.url), 303)
    response.cookies.set(SESSION_COOKIE, token, sessionCookieOptions(request))
    return response
  }

  const response = NextResponse.json({
    user: { email: user.email, isSuperAdmin: user.isSuperAdmin },
  })
  response.cookies.set(SESSION_COOKIE, token, sessionCookieOptions(request))
  return response
}
