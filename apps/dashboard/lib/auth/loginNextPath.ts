const LOGIN_DEFAULT_NEXT = '/overview'

/** Resolve post-login redirect from ?next= (safe internal paths only). */
export function resolveLoginNextPath(raw: string | null | undefined): string {
  if (raw == null || raw.trim() === '') return LOGIN_DEFAULT_NEXT

  const trimmed = raw.trim()
  if (trimmed === '/') return LOGIN_DEFAULT_NEXT

  if (!trimmed.startsWith('/') || trimmed.startsWith('//')) {
    return LOGIN_DEFAULT_NEXT
  }
  if (trimmed.includes('://') || trimmed.includes('\\') || trimmed.includes('@')) {
    return LOGIN_DEFAULT_NEXT
  }

  const pathOnly = trimmed.split(/[?#]/)[0] || ''
  if (pathOnly === '/' || pathOnly === '') return LOGIN_DEFAULT_NEXT
  if (pathOnly === '/login') return LOGIN_DEFAULT_NEXT

  return pathOnly
}
