import { requireSessionOrRedirect } from '@/lib/auth/requireSession'

export const dynamic = 'force-dynamic'

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  await requireSessionOrRedirect()
  return children
}
