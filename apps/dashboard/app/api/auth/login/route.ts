/**
 * POST /api/auth/login — authenticate against the neuroenterprise `app_user`
 * table and set a signed HTTP-only session cookie.
 *
 * Node.js runtime (uses pg + bcryptjs). Body: { email, password }.
 * Always returns a generic error on failure — never reveals whether the email
 * exists, is inactive, or the password was wrong.
 */
import { type NextRequest, NextResponse } from 'next/server'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'
import { isSampleWorkspaceAuthEnabled, verifySampleCredentials } from '@/lib/auth/sampleUser'
import { verifyCredentials } from '@/lib/auth/users'
import { createSessionToken, SESSION_COOKIE, SESSION_MAX_AGE } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function sessionCookieSecure(request: NextRequest): boolean {
  if (process.env.NODE_ENV !== 'production') return false
  const proto = request.headers.get('x-forwarded-proto')
  if (proto) return proto === 'https'
  const host = (request.headers.get('host') ?? '').toLowerCase()
  // Local `pnpm start` on http://localhost must still receive the session cookie.
  if (host.startsWith('localhost') || host.startsWith('127.0.0.1')) return false
  return true
}

function withSessionCookie(
  response: NextResponse,
  token: string,
  request: NextRequest,
): NextResponse {
  response.cookies.set(SESSION_COOKIE, token, {
    httpOnly: true,
    secure: sessionCookieSecure(request),
    sameSite: 'lax',
    path: '/',
    maxAge: SESSION_MAX_AGE,
  })
  return response
}

export async function POST(request: NextRequest) {
  let email = ''
  let password = ''
  let redirectAfterLogin = false
  let nextRaw: string | undefined
  try {
    const body = await request.json()
    email = typeof body?.email === 'string' ? body.email.trim() : ''
    password = typeof body?.password === 'string' ? body.password : ''
    redirectAfterLogin = body?.redirect === true
    nextRaw = typeof body?.next === 'string' ? body.next : undefined
  } catch {
    return NextResponse.json({ error: 'Invalid request body' }, { status: 400 })
  }

  if (!email || !password) {
    return NextResponse.json({ error: 'Email and password are required' }, { status: 400 })
  }

  let user
  try {
    user = isSampleWorkspaceAuthEnabled()
      ? await verifySampleCredentials(email, password)
      : await verifyCredentials(email, password)
  } catch (err) {
    const e = err as Error & { code?: string }
    console.error('[auth] login error:', e.message, e.code ? `code=${e.code}` : '')
    return NextResponse.json({ error: 'Authentication service unavailable' }, { status: 503 })
  }

  if (!user) {
    return NextResponse.json({ error: 'Invalid email or password' }, { status: 401 })
  }

  const token = await createSessionToken({
    sub: user.userId,
    email: user.email,
    admin: user.isSuperAdmin,
  })

  if (redirectAfterLogin) {
    const nextPath = resolveLoginNextPath(nextRaw)
    const res = NextResponse.redirect(new URL(nextPath, request.url), 303)
    return withSessionCookie(res, token, request)
  }

  const res = NextResponse.json({
    user: { email: user.email, isSuperAdmin: user.isSuperAdmin },
  })
  return withSessionCookie(res, token, request)
}
