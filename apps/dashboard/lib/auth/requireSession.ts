import { cookies, headers } from 'next/headers'
import { redirect } from 'next/navigation'
import { resolveLoginNextPath } from './loginNextPath'
import { SESSION_COOKIE, verifySessionToken } from './session'

async function loginRedirectPath(): Promise<string> {
  const pathname = (await headers()).get('x-aep-pathname')
  const next = resolveLoginNextPath(pathname)
  return `/login?next=${encodeURIComponent(next)}`
}

/** Server Component guard — runs in Node with full env access (not Edge middleware). */
export async function requireSessionOrRedirect(): Promise<void> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value
  const session = await verifySessionToken(token)
  if (!session) {
    redirect(await loginRedirectPath())
  }
}

export async function redirectIfAuthenticated(nextRaw?: string | null): Promise<void> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value
  const session = await verifySessionToken(token)
  if (session) {
    redirect(resolveLoginNextPath(nextRaw))
  }
}
