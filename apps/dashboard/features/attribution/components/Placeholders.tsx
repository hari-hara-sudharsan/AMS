'use client';

/**
 * Empty and loading placeholders.
 */

export function Empty({ msg }: { msg: string }) {
  return <p className="text-xs text-slate-400 text-center py-10">{msg}</p>;
}
export function Loading() {
  return (
    <div className="flex items-center justify-center py-12 gap-2 text-xs text-slate-400">
      <span className="w-3 h-3 border-2 border-slate-300 border-t-transparent rounded-full animate-spin" />
      Loading…
    </div>
  );
}

// ===========================================================================
// Tab 1 — Tag Breakdown
// ===========================================================================
