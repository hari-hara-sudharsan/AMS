'use client'

/**
 * Route shell for /overview.
 *
 * ADR-0010 Phase 4: app/ holds routing only. The screen itself lives in
 * features/overview/components/OverviewView.tsx.
 */
import { OverviewView } from '@/features/overview/components/OverviewView'

export default function OverviewPage() {
  return <OverviewView />
}
