/**
 * GET /api/auth/me — return the current session user, or 401 if unauthenticated.
 * Used by client components (e.g. the header) to show who is signed in.
 */
import { type NextRequest, NextResponse } from 'next/server'
import { verifySessionToken, SESSION_COOKIE } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(request: NextRequest) {
  const token = request.cookies.get(SESSION_COOKIE)?.value
  const session = await verifySessionToken(token)
  if (!session) {
    return NextResponse.json({ user: null }, { status: 401 })
  }
  return NextResponse.json({
    user: { email: session.email, isSuperAdmin: session.admin },
  })
}
