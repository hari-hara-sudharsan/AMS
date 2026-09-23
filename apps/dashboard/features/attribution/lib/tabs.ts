/**
 * The three attribution tabs.
 */

export type TabKey = 'breakdown' | 'chargeback' | 'compliance';
export const TABS: { key: TabKey; label: string }[] = [
  { key: 'breakdown', label: 'Tag Breakdown' },
  { key: 'chargeback', label: 'Chargeback Dashboard' },
  { key: 'compliance', label: 'Tag Compliance' },
];
