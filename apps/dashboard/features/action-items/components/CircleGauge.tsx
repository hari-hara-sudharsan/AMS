'use client';

/**
 * Circular percentage gauge used by the optimization insight.
 */

export function CircleGauge({
  value, label, sub, color = 'green', size = 88, unit = '', subLabel = '', labelClassName = '',
}: {
  value: number; label: string; sub: string; color?: 'green' | 'gray'; size?: number; unit?: string; subLabel?: string; labelClassName?: string;
}) {
  const sw = 6;
  const r = (size - sw * 2) / 2;
  const cx = size / 2;
  const cy = size / 2;
  const circ = 2 * Math.PI * r;
  const pctArc = Math.min(1, Math.max(0, value / 100));
  const dash = pctArc * circ;
  const stroke = color === 'green' ? '#10b981' : '#cbd5e1';
  return (
    <div className="flex flex-col items-center gap-1">
      {label && <p className={`text-[10px] font-semibold text-slate-400 uppercase tracking-wider text-center ${labelClassName}`}>{label}</p>}
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} style={{ transform: 'rotate(-90deg)' }}>
          <circle cx={cx} cy={cy} r={r} fill="none" stroke="#f1f5f9" strokeWidth={sw} />
          <circle cx={cx} cy={cy} r={r} fill="none" stroke={stroke} strokeWidth={sw}
            strokeDasharray={`${dash} ${circ - dash}`} strokeLinecap="round" />
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center leading-tight">
          <span className="text-2xl font-bold text-slate-800">{Math.round(value)}{unit}</span>
          {subLabel && <span className="text-[10px] text-slate-400 mt-0.5">{subLabel}</span>}
        </div>
      </div>
      {sub && <p className="text-[11px] text-slate-400 text-center">{sub}</p>}
    </div>
  );
}

/**
 * Renders a plain-English, business-friendly explanation of an optimization
 * action item — instead of raw payload keys like `cache_params: [object Object]`.
 * Falls back to a cleaned key/value table for kinds without a custom view.
 */
