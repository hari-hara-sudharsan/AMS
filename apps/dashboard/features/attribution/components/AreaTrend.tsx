'use client';

/**
 * Attributed-vs-total area trend.
 */
import { fmtUsd } from '../lib/format';

export function AreaTrend({ points }: { points: { label: string; attributed: number; total: number }[] }) {
  if (points.length === 0) return <p className="text-xs text-slate-400 text-center py-10">No data</p>;
  const w = 640, h = 190, padL = 52, padR = 16, padT = 10, padB = 28;
  const maxV = Math.max(...points.map(p => p.total), 1e-9);
  const plotW = w - padL - padR, plotH = h - padT - padB;
  const x = (i: number) => points.length === 1 ? padL + plotW / 2 : padL + (i * plotW) / (points.length - 1);
  const y = (v: number) => h - padB - (v / maxV) * plotH;
  const line = (sel: (p: typeof points[0]) => number) =>
    points.map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i)},${y(sel(p))}`).join(' ');
  const areaTop = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i)},${y(p.attributed)}`).join(' ')
    + ` L${x(points.length - 1)},${h - padB} L${x(0)},${h - padB} Z`;
  // Y-axis ticks at 0 / 25% / 50% / 75% / 100% of maxV
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(f => ({ v: f * maxV, yPx: y(f * maxV) }));
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full" style={{ maxHeight: 210 }}>
      {/* Y-axis grid + labels */}
      {yTicks.map(({ v, yPx }) => (
        <g key={v}>
          <line x1={padL} x2={w - padR} y1={yPx} y2={yPx} stroke="#f1f5f9" strokeWidth={1} />
          <text x={padL - 4} y={yPx + 3} textAnchor="end" fill="#94a3b8" style={{ fontSize: 9 }}>{fmtUsd(v)}</text>
        </g>
      ))}
      <path d={areaTop} fill="rgb(52 211 153 / 0.15)" />
      <path d={line(p => p.total)} fill="none" stroke="rgb(148 163 184)" strokeWidth={1.5} strokeDasharray="4 3" />
      <path d={line(p => p.attributed)} fill="none" stroke="rgb(16 185 129)" strokeWidth={2} />
      {points.map((p, i) => (
        <g key={i}>
          <circle cx={x(i)} cy={y(p.total)} r={2} fill="rgb(148 163 184)" />
          <circle cx={x(i)} cy={y(p.attributed)} r={2.5} fill="rgb(16 185 129)" />
          <text x={x(i)} y={h - 8} textAnchor="middle" fill="#94a3b8" style={{ fontSize: 10 }}>{p.label}</text>
        </g>
      ))}
    </svg>
  );
}
