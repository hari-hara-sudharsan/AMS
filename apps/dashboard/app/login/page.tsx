import { Suspense } from 'react'
import LoginFormClient from './LoginFormClient'

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-canvas-50" />}>
      <LoginFormClient />
    </Suspense>
  )
}
