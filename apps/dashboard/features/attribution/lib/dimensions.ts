/**
 * Breakdown dimensions: labels, display order, badge styling.
 */
import { type BreakdownDimension, type BreakdownRow } from '../../../lib/types';

export const DIM_LABELS: Record<BreakdownDimension, string> = {
  team: 'Team',
  feature: 'Feature',
  environment: 'Environment',
  user_segment: 'User Segment',
  agent_name: 'Agent Name',
  usecase: 'Usecase',
};
export const DIM_ORDER: BreakdownDimension[] = [
  'team', 'feature', 'environment', 'user_segment', 'agent_name', 'usecase',
];

export function badgeStyle(badge: BreakdownRow['badge']): { text: string; cls: string } | null {
  if (badge === 'HIGH_COST_TASK') return { text: 'HIGH COST/TASK', cls: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200' };
  if (badge === 'HIGH_VOLUME') return { text: 'HIGH VOLUME', cls: 'bg-blue-50 text-blue-700 ring-1 ring-blue-200' };
  return null;
}

// ---------------------------------------------------------------------------
// Tiny inline charts (no chart lib dependency)
// ---------------------------------------------------------------------------
