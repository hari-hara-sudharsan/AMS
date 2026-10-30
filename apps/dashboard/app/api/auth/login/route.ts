/**
 * POST /api/auth/login — authenticate against the neuroenterprise `app_user`
 * table and set a signed HTTP-only session cookie.
 *
 * Accepts JSON (API/tests) or form POST (browser login form).
 */
import { type NextRequest, NextResponse } from 'next/server'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'
import { parseLoginRequest } from '@/lib/auth/parseLoginRequest'
import { authenticateLogin } from '@/lib/auth/authenticate'
import { sessionCookieOptions } from '@/lib/auth/sessionCookie'
import { createSessionToken, SESSION_COOKIE, SESSION_MAX_AGE } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function POST(request: NextRequest) {
  let email = ''
  let password = ''
  let redirectAfterLogin = false
  let nextRaw: string | undefined
  const parsed = await parseLoginRequest(request)
  email = parsed.email
  password = parsed.password
  redirectAfterLogin = parsed.redirectAfterLogin
  nextRaw = parsed.nextRaw

  if (!email || !password) {
    return NextResponse.json({ error: 'Email and password are required' }, { status: 400 })
  }

  let user
  try {
    user = await authenticateLogin(email, password)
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

  let token: string
  try {
    token = await createSessionToken({
      sub: user.userId,
      email: user.email,
      admin: user.isSuperAdmin,
    })
  } catch (err) {
    console.error('[auth] session token error:', err instanceof Error ? err.message : err)
    const isFormLogin = !(request.headers.get('content-type') ?? '').includes('application/json')
    if (isFormLogin) {
      const loginUrl = new URL('/login', request.url)
      loginUrl.searchParams.set('error', 'unavailable')
      loginUrl.searchParams.set('next', resolveLoginNextPath(nextRaw))
      return NextResponse.redirect(loginUrl, 303)
    }
    return NextResponse.json({ error: 'Authentication service unavailable' }, { status: 503 })
  }

  const nextPath = resolveLoginNextPath(nextRaw)
  const shouldRedirect =
    redirectAfterLogin ||
    !(request.headers.get('content-type') ?? '').includes('application/json')

  if (shouldRedirect) {
    const response = NextResponse.redirect(new URL(nextPath, request.url), 303)
    response.cookies.set(SESSION_COOKIE, token, sessionCookieOptions(request, SESSION_MAX_AGE))
    return response
  }

  const response = NextResponse.json({
    user: { email: user.email, isSuperAdmin: user.isSuperAdmin },
  })
  response.cookies.set(SESSION_COOKIE, token, sessionCookieOptions(request, SESSION_MAX_AGE))
  return response
}
