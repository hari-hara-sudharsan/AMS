'use client';

/**
 * Renders an action item's non-internal payload keys as a table.
 */

export function PayloadTable({ payload }: { payload: Record<string, unknown> }) {
  const entries = Object.entries(payload);
  return (
    <div className="rounded-lg border border-slate-200 overflow-hidden text-xs">
      <div className="grid grid-cols-2 bg-slate-50 border-b border-slate-200 px-4 py-2 text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
        <span>Parameter</span><span>Value</span>
      </div>
      {entries.map(([key, val]) => (
        <div key={key} className="grid grid-cols-2 px-4 py-2.5 border-b border-slate-100 last:border-0">
          <span className="font-mono text-slate-600">{key}</span>
          <span className="font-mono text-slate-800">{String(val)}</span>
        </div>
      ))}
    </div>
  );
}
