'use client';

/**
 * One before/after metric tile.
 */
import { Metric, Text } from '@tremor/react';
import { type ReactNode } from 'react';

export function MetricTile({
  label,
  value,
  hint,
  tone = 'default',
}: {
  label: string;
  value: ReactNode;
  hint: ReactNode;
  tone?: 'default' | 'good' | 'warn';
}) {
  const toneClass = { default: 'text-slate-900', good: 'text-emerald-600', warn: 'text-amber-600' }[tone];
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <Text className="text-[10px] font-semibold uppercase tracking-[0.24em] text-slate-400">{label}</Text>
      <Metric className={`mt-1 text-2xl ${toneClass}`}>{value}</Metric>
      <Text className="mt-1 text-xs text-slate-400">{hint}</Text>
    </div>
  );
}
