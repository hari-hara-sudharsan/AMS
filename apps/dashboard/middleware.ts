/**
 * Route protection: every page except the login page and the auth API requires
 * a valid signed session cookie. Unauthenticated users are redirected to /login
 * with a ?next= return path; unauthenticated API calls get a 401 JSON.
 *
 * Runs on the Edge runtime, so it imports ONLY the Web Crypto-based session
 * verifier (no pg / bcryptjs). Static assets and Next internals are excluded
 * via the matcher below.
 */
import { type NextRequest, NextResponse } from 'next/server'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'
import { verifySessionToken, SESSION_COOKIE } from '@/lib/auth/session'

const PUBLIC_PATHS = ['/login', '/api/auth/login', '/api/auth/logout']

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl

  if (pathname === '/login') {
    const session = await verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value)
    if (session) {
      const dest = resolveLoginNextPath(request.nextUrl.searchParams.get('next'))
      return NextResponse.redirect(new URL(dest, request.url))
    }
    return NextResponse.next()
  }

  const isPublic = PUBLIC_PATHS.some(
    (p) => pathname === p || pathname.startsWith(p + '/'),
  )
  if (isPublic) return NextResponse.next()

  const token = request.cookies.get(SESSION_COOKIE)?.value
  const session = await verifySessionToken(token)
  if (session) return NextResponse.next()

  // Unauthenticated API calls → 401 JSON (don't redirect fetch()).
  if (pathname.startsWith('/api/')) {
    return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
  }

  // Unauthenticated page → redirect to login with a return path.
  const loginUrl = new URL('/login', request.url)
  loginUrl.searchParams.set('next', pathname)
  return NextResponse.redirect(loginUrl)
}

export const config = {
  // Protect everything except Next internals and public static files. `fonts/`
  // must stay public: the login page (no session yet) loads /fonts/*.woff2, and
  // redirecting those to /login hands the browser HTML instead of a font.
  matcher: [
    '/((?!_next/static|_next/image|favicon.ico|icon.svg|fonts/|.*\\.png$|.*\\.jpg$|.*\\.svg$).*)',
  ],
}
