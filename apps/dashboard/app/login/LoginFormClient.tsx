'use client'

import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'next/navigation'
import { Loader2 } from 'lucide-react'
import { resolveLoginNextPath } from '@/lib/auth/loginNextPath'

export default function LoginFormClient() {
  const searchParams = useSearchParams()
  const nextPath = resolveLoginNextPath(searchParams.get('next'))
  const errorParam = searchParams.get('error')
  const authError =
    errorParam === 'invalid'
      ? 'Invalid email or password'
      : errorParam === 'unavailable'
        ? 'Sign-in is not configured. Set AMS_SAMPLE_WORKSPACE=true in .env.local and restart the dev server.'
        : ''

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(authError)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const res = await fetch('/api/auth/login', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email: email.trim(),
          password,
          next: nextPath,
        }),
      })
      if (res.ok) {
        window.location.assign(nextPath)
        return
      }
      const data = (await res.json().catch(() => ({}))) as { error?: string }
      if (res.status === 401) {
        setError('Invalid email or password')
      } else if (res.status === 503) {
        setError(
          data.error?.includes('unconfigured')
            ? 'Sign-in is not configured. Set AMS_SAMPLE_WORKSPACE=true in .env.local and restart the dev server.'
            : 'Authentication service unavailable. Try again in a moment.',
        )
      } else {
        setError(data.error ?? 'Sign-in failed')
      }
    } catch {
      setError('Sign-in failed — check that the dashboard dev server is running.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-canvas-50">
      <div className="relative flex flex-1 flex-col justify-between px-8 py-12 lg:px-16 lg:py-20 bg-graphite-950 text-white overflow-hidden">
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.35]"
          aria-hidden
          style={{
            background:
              'radial-gradient(ellipse 80% 60% at 20% 20%, rgba(79, 70, 229, 0.25), transparent 55%), radial-gradient(ellipse 60% 50% at 80% 80%, rgba(255,255,255,0.06), transparent 50%)',
          }}
        />
        <div className="relative">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 text-sm font-bold tracking-tight ring-1 ring-white/10">
              AMS
            </span>
            <span className="text-sm font-medium text-white/80">Agent Economics</span>
          </div>
        </div>
        <div className="relative mt-16 lg:mt-0 max-w-md space-y-4">
          <h1 className="text-display-sm lg:text-display font-semibold tracking-tight text-balance">
            Understand and control the economics of intelligent systems.
          </h1>
          <p className="text-body-md text-white/55 leading-relaxed">
            Monitor spend, attribution, and risk across your agent ecosystem — with a single,
            intentional view of what matters.
          </p>
        </div>
        <p className="relative text-xs text-white/35 mt-12 lg:mt-0">Secure access to AMS</p>
      </div>

      <div className="flex flex-1 items-center justify-center px-6 py-12 lg:px-16 bg-canvas-50">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <span className="inline-flex h-9 items-center rounded-lg bg-graphite-950 px-2.5 text-xs font-bold text-white">
              AMS
            </span>
          </div>
          <h2 className="text-display-sm text-graphite-950 tracking-tight">Sign in</h2>
          <p className="mt-2 text-body-md text-graphite-500">Use your account to continue.</p>

          <form className="mt-8 space-y-5" onSubmit={handleSubmit}>
            <div>
              <label htmlFor="email" className="block text-sm font-medium text-graphite-800 mb-1.5">
                Email
              </label>
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="username"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="ams-input"
                placeholder="you@company.com"
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-sm font-medium text-graphite-800 mb-1.5">
                Password
              </label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="ams-input"
                placeholder="Enter your password"
              />
            </div>

            {error && (
              <div
                className="rounded-xl border border-danger-200/80 bg-danger-50/50 px-3 py-2.5 text-xs text-danger-700"
                role="alert"
              >
                {error}
              </div>
            )}

            <button type="submit" disabled={loading} className="ams-btn-primary w-full">
              {loading ? (
                <>
                  <Loader2 size={16} className="animate-spin" aria-hidden />
                  Signing in…
                </>
              ) : (
                'Sign in'
              )}
            </button>
          </form>
        </div>
      </div>
    </div>
  )
}
