import type { NextRequest } from 'next/server'

export interface LoginRequestPayload {
  email: string
  password: string
  redirectAfterLogin: boolean
  nextRaw?: string
}

function payloadFromSearchParams(params: URLSearchParams): LoginRequestPayload {
  const redirectField = params.get('redirect')
  const next = params.get('next')
  return {
    email: String(params.get('email') ?? '').trim(),
    password: String(params.get('password') ?? ''),
    redirectAfterLogin:
      redirectField === 'true' || redirectField === '1' || redirectField === 'on',
    nextRaw: next && next.length > 0 ? next : undefined,
  }
}

export async function parseLoginRequest(request: NextRequest): Promise<LoginRequestPayload> {
  const contentType = request.headers.get('content-type') ?? ''

  if (contentType.includes('application/json')) {
    const body = await request.json()
    return {
      email: typeof body?.email === 'string' ? body.email.trim() : '',
      password: typeof body?.password === 'string' ? body.password : '',
      redirectAfterLogin: body?.redirect === true,
      nextRaw: typeof body?.next === 'string' ? body.next : undefined,
    }
  }

  if (contentType.includes('multipart/form-data')) {
    const form = await request.formData()
    const redirectField = form.get('redirect')
    return {
      email: String(form.get('email') ?? '').trim(),
      password: String(form.get('password') ?? ''),
      redirectAfterLogin: redirectField === 'true' || redirectField === '1' || redirectField === 'on',
      nextRaw: String(form.get('next') ?? '') || undefined,
    }
  }

  if (
    contentType.includes('application/x-www-form-urlencoded') ||
    request.method === 'POST'
  ) {
    const raw = await request.text()
    if (!raw.trim()) {
      return { email: '', password: '', redirectAfterLogin: false }
    }
    return payloadFromSearchParams(new URLSearchParams(raw))
  }

  return { email: '', password: '', redirectAfterLogin: false }
}
