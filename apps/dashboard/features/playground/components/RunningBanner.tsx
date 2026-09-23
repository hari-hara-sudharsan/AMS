'use client';

/**
 * In-progress banner shown while a run streams.
 */
import { Loader2 } from 'lucide-react';

export function RunningBanner({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <Loader2 size={16} className="shrink-0 animate-spin text-indigo-500" />
      <p className="text-sm font-semibold text-slate-700">{label}</p>
    </div>
  );
}
