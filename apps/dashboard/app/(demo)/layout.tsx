import DemoShell from './DemoShell'
import { requireSessionOrRedirect } from '@/lib/auth/requireSession'

export const dynamic = 'force-dynamic'
export const revalidate = 0

export default async function DemoLayout({ children }: { children: React.ReactNode }) {
  await requireSessionOrRedirect()
  return <DemoShell>{children}</DemoShell>
}
