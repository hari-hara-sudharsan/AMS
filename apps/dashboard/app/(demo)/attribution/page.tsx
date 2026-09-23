'use client';

/**
 * Route shell for /attribution.
 *
 * ADR-0010 Phase 4: app/ holds routing only. The screen itself lives in
 * features/attribution/components/AttributionView.tsx.
 */
import { AttributionView } from '@/features/attribution/components/AttributionView';

export default function AttributionPage() {
  return <AttributionView />;
}
