'use client';

/**
 * Before/after prompt panel used by the compression insight.
 */

export function PromptPreview({ label, text, tone }: { label: string; text: string; tone: 'before' | 'after' }) {
  const cls = tone === 'after'
    ? 'border-emerald-200 bg-emerald-50/60'
    : 'border-slate-200 bg-slate-50';
  return (
    <div className={`rounded-lg border ${cls} p-3`}>
      <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-1.5">{label}</p>
      <p className="text-xs text-slate-700 leading-relaxed whitespace-pre-wrap break-words max-h-32 overflow-y-auto font-mono">
        {text}
      </p>
    </div>
  );
}
