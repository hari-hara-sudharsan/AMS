'use client';

/**
 * Route shell for /playground.
 *
 * ADR-0010 Phase 4: app/ holds routing only. The screen itself lives in
 * features/playground/components/PlaygroundView.tsx.
 */
import { PlaygroundView } from '@/features/playground/components/PlaygroundView';

export default function PlaygroundPage() {
  return <PlaygroundView />;
}
