import { Suspense } from 'react'
import LoginFormClient from './LoginFormClient'
import { redirectIfAuthenticated } from '@/lib/auth/requireSession'

type Props = {
  searchParams: Promise<{ next?: string }>
}

export default async function LoginPage({ searchParams }: Props) {
  const params = await searchParams
  await redirectIfAuthenticated(params.next)
  return (
    <Suspense fallback={<div className="min-h-screen bg-canvas-50" />}>
      <LoginFormClient />
    </Suspense>
  )
}
