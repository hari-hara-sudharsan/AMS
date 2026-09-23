'use client';

/**
 * Small labelled stat tile used across the action-item modal.
 */

export function StatCard({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-graphite-200/70 bg-canvas-50/40 px-3 py-2.5">
      <p className="text-[10px] text-graphite-500 uppercase tracking-[0.08em] mb-1 font-semibold">{label}</p>
      <p className="text-lg font-semibold text-graphite-950 tabular-nums leading-tight tracking-tight">{value}</p>
      {sub && <p className="text-caption text-graphite-500 mt-1">{sub}</p>}
    </div>
  );

}
