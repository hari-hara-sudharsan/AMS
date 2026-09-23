'use client';

/**
 * Multi-series line trend with a stable colour ramp.
 */

export const TREND_COLORS = ['#6366f1', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#0ea5e9'];
export function MultiLineTrend({ dates, series }: { dates: string[]; series: { name: string; values: number[] }[] }) {
  if (dates.length === 0 || series.length === 0)
    return <p className="text-xs text-slate-400 text-center py-10">No data</p>;

  const w = 640, h = 200, padL = 30, padR = 16, padT = 10, padB = 22;
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const single = dates.length === 1;
  const x = (i: number) => single ? padL + plotW / 2 : padL + (i * plotW) / (dates.length - 1);

  // Dynamic Y-range from actual data — no hardcoded 0–100.
  const allVals = series.flatMap(s => s.values);
  const dataMin = Math.min(...allVals);
  const dataMax = Math.max(...allVals, 0.1);
  // Floor: step down in 5pp increments, at least 5pp below min, never below 0.
  const yFloor = dataMin > 50 ? Math.max(0, Math.floor((dataMin - 5) / 5) * 5) : 0;
  const yCeil = Math.min(100, Math.ceil((dataMax + 2) / 5) * 5);
  const yRange = yCeil - yFloor || 1;

  const y = (v: number) => h - padB - ((Math.max(yFloor, Math.min(yCeil, v)) - yFloor) / yRange) * plotH;

  // Grid lines: 5–6 evenly-spaced ticks within the range.
  const tickStep = yRange <= 10 ? 2 : yRange <= 20 ? 5 : yRange <= 50 ? 10 : 25;
  const firstTick = Math.ceil(yFloor / tickStep) * tickStep;
  const ticks: number[] = [];
  for (let t = firstTick; t <= yCeil; t += tickStep) ticks.push(t);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full" style={{ maxHeight: 220 }}>
      {ticks.map(g => (
        <g key={g}>
          <line x1={padL} x2={w - padR} y1={y(g)} y2={y(g)} stroke="#f1f5f9" strokeWidth={1} />
          <text x={padL - 4} y={y(g) + 3} textAnchor="end" fill="#cbd5e1" style={{ fontSize: 9 }}>{g}%</text>
        </g>
      ))}
      {series.map((s, si) => {
        const color = TREND_COLORS[si % TREND_COLORS.length];
        return (
          <g key={s.name}>
            {!single && (
              <path fill="none" stroke={color} strokeWidth={1.5}
                d={s.values.map((v, i) => `${i === 0 ? 'M' : 'L'}${x(i)},${y(v)}`).join(' ')} />
            )}
            {s.values.map((v, i) => (
              <circle key={i} cx={x(i)} cy={y(v)} r={2} fill={color} />
            ))}
          </g>
        );
      })}
      {dates.map((d, i) => (i % Math.ceil(dates.length / 6) === 0 || single) && (
        <text key={i} x={x(i)} y={h - 6} textAnchor="middle" fill="#94a3b8" style={{ fontSize: 9 }}>
          {d.slice(5)}
        </text>
      ))}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Shared bits
// ---------------------------------------------------------------------------
