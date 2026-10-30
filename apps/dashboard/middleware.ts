/**
 * Middleware: attach pathname for server-side auth redirects; protect /api/* only.
 * Page routes are gated in Server Component layouts (Node) so session verification
 * sees the same env as the login API (Edge middleware env can omit secrets).
 */
import { type NextRequest, NextResponse } from 'next/server'
import { verifySessionToken, SESSION_COOKIE } from '@/lib/auth/session'
import { isSimulationMode } from '@/lib/simulation/env'
import { simulateApiRequest } from '@/lib/simulation/handler'

const PUBLIC_API_PREFIXES = ['/api/auth/login', '/api/auth/logout']

export async function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl
  const requestHeaders = new Headers(request.headers)
  requestHeaders.set('x-aep-pathname', pathname)

  if (!pathname.startsWith('/api/')) {
    return NextResponse.next({ request: { headers: requestHeaders } })
  }

  const isPublic = PUBLIC_API_PREFIXES.some(
    (p) => pathname === p || pathname.startsWith(p + '/'),
  )
  if (isPublic) {
    return NextResponse.next({ request: { headers: requestHeaders } })
  }

  const session = await verifySessionToken(request.cookies.get(SESSION_COOKIE)?.value)
  if (session) {
    // Simulation mode answers BFF calls here, skipping the route + upstream hop.
    if (isSimulationMode()) {
      const simulated = await simulateApiRequest(request)
      if (simulated) return simulated
    }
    return NextResponse.next({ request: { headers: requestHeaders } })
  }

  return NextResponse.json({ error: 'Unauthorized' }, { status: 401 })
}

export const config = {
  matcher: [
    '/((?!_next/static|_next/image|favicon.ico|icon.svg|fonts/|.*\\.png$|.*\\.jpg$|.*\\.svg$).*)',
  ],
}
