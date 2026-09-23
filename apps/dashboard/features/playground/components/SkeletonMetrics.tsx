'use client';

/**
 * Loading skeleton for the metric row.
 */

export function SkeletonMetrics() {
  return (
    <div className="animate-pulse space-y-4">
      <div className="space-y-1.5">
        <div className="h-2 w-28 rounded bg-slate-200" />
        <div className="h-5 w-44 rounded bg-slate-200" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3 h-2 w-16 rounded bg-slate-200" />
            <div className="mb-2 h-7 w-20 rounded bg-slate-200" />
            <div className="h-2 w-28 rounded bg-slate-100" />
          </div>
        ))}
      </div>
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-3 h-3 w-20 rounded bg-slate-200" />
        <div className="space-y-3">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="space-y-1">
              <div className="flex justify-between">
                <div className="h-2.5 w-24 rounded bg-slate-100" />
                <div className="h-2.5 w-14 rounded bg-slate-100" />
              </div>
              <div className="h-1.5 w-full rounded-full bg-slate-100" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
