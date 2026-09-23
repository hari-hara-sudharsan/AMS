'use client';

/**
 * Loading skeleton for the action-item list.
 */

export function SkeletonActionItems() {
  return (
    <div className="animate-pulse space-y-4">
      <div className="space-y-1.5">
        <div className="h-2 w-36 rounded bg-slate-200" />
        <div className="h-5 w-32 rounded bg-slate-200" />
      </div>
      <div className="space-y-2.5">
        {[0, 1, 2].map((i) => (
          <div key={i} className="rounded-xl border border-slate-200 bg-white p-3.5">
            <div className="flex items-start gap-3">
              <div className="h-8 w-8 shrink-0 rounded-lg bg-slate-100" />
              <div className="flex-1 space-y-1.5">
                <div className="h-3 w-3/4 rounded bg-slate-200" />
                <div className="h-2.5 w-full rounded bg-slate-100" />
                <div className="h-2.5 w-2/3 rounded bg-slate-100" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------
