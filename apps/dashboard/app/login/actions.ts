'use server'

import { cookies, headers } from 'next/headers'
import { redirect } from 'next/navigation'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'
import { verifySampleCredentials } from '@/lib/auth/sampleUser'
import { shouldUseSampleWorkspaceAuth } from '@/lib/auth/sampleWorkspaceEnv'
import { sessionCookieOptionsFromProtocol } from '@/lib/auth/sessionCookie'
import { createSessionToken, SESSION_COOKIE, SESSION_MAX_AGE } from '@/lib/auth/session'
import { verifyCredentials } from '@/lib/auth/users'

/**
 * Primary browser login path — sets the session via next/headers cookies() then
 * server-redirects. More reliable than form POST → API 303 on some Windows setups.
 */
export async function loginWithPassword(formData: FormData): Promise<void> {
  const email = String(formData.get('email') ?? '').trim()
  const password = String(formData.get('password') ?? '')
  const nextRaw = String(formData.get('next') ?? '')
  const nextPath = resolveLoginNextPath(nextRaw || undefined)

  if (!email || !password) {
    redirect(
      `/login?error=invalid&next=${encodeURIComponent(nextPath)}`,
    )
  }

  let user
  try {
    user = shouldUseSampleWorkspaceAuth()
      ? await verifySampleCredentials(email, password)
      : await verifyCredentials(email, password)
  } catch (err) {
    const e = err as Error
    console.error('[auth] login action error:', e.message)
    redirect(`/login?error=unavailable&next=${encodeURIComponent(nextPath)}`)
  }

  if (!user) {
    redirect(`/login?error=invalid&next=${encodeURIComponent(nextPath)}`)
  }

  const token = await createSessionToken({
    sub: user.userId,
    email: user.email,
    admin: user.isSuperAdmin,
  })

  const headerList = await headers()
  const proto = headerList.get('x-forwarded-proto') ?? 'http'
  const cookieStore = await cookies()
  cookieStore.set(
    SESSION_COOKIE,
    token,
    sessionCookieOptionsFromProtocol(proto, SESSION_MAX_AGE),
  )

  redirect(nextPath)
}
