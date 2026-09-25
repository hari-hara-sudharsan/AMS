import type { NextRequest } from 'next/server'

export interface LoginRequestPayload {
  email: string
  password: string
  redirectAfterLogin: boolean
  nextRaw?: string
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

  if (
    contentType.includes('application/x-www-form-urlencoded') ||
    contentType.includes('multipart/form-data') ||
    (request.method === 'POST' && !contentType.includes('application/json'))
  ) {
    const form = await request.formData()
    const redirectField = form.get('redirect')
    return {
      email: String(form.get('email') ?? '').trim(),
      password: String(form.get('password') ?? ''),
      redirectAfterLogin: redirectField === 'true' || redirectField === '1' || redirectField === 'on',
      nextRaw: String(form.get('next') ?? '') || undefined,
    }
  }

  return { email: '', password: '', redirectAfterLogin: false }
}
