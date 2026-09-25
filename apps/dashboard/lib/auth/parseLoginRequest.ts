import type { NextRequest } from 'next/server'

export interface LoginRequestPayload {
  email: string
  password: string
  redirectAfterLogin: boolean
  nextRaw?: string
}

function payloadFromForm(form: FormData): LoginRequestPayload {
  const redirectField = form.get('redirect')
  const next = form.get('next')
  return {
    email: String(form.get('email') ?? '').trim(),
    password: String(form.get('password') ?? ''),
    redirectAfterLogin:
      redirectField === 'true' || redirectField === '1' || redirectField === 'on',
    nextRaw: next && String(next).length > 0 ? String(next) : undefined,
  }
}

export async function parseLoginRequest(request: NextRequest): Promise<LoginRequestPayload> {
  const contentType = request.headers.get('content-type') ?? ''

  if (contentType.includes('application/json')) {
    try {
      const body = await request.json()
      return {
        email: typeof body?.email === 'string' ? body.email.trim() : '',
        password: typeof body?.password === 'string' ? body.password : '',
        redirectAfterLogin: body?.redirect === true,
        nextRaw: typeof body?.next === 'string' ? body.next : undefined,
      }
    } catch {
      return { email: '', password: '', redirectAfterLogin: false }
    }
  }

  try {
    const form = await request.formData()
    return payloadFromForm(form)
  } catch {
    return { email: '', password: '', redirectAfterLogin: false }
  }
}
