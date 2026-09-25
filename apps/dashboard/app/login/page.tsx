import { Suspense } from 'react'
import LoginFormClient from './LoginFormClient'
import { loginWithPassword } from './actions'

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-canvas-50" />}>
      <LoginFormClient loginAction={loginWithPassword} />
    </Suspense>
  )
}
