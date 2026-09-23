'use client';

/**
 * Team x feature heatmap.
 */
import { type AttributionBreakdownResponse } from '../../../lib/types';
import { fmtCpt, fmtUsd } from '../lib/format';

export function Heatmap({ data, metric }: { data: AttributionBreakdownResponse; metric: 'spend' | 'cost_task' }) {
  const { rows, cols, spend, cost_per_task } = data.heatmap;
  const grid = metric === 'spend' ? spend : cost_per_task;
  const flat = grid.flat().filter((v): v is number => v !== null && v > 0);
  const max = flat.length ? Math.max(...flat) : 1;
  const cell = (v: number | null) => {
    if (v === null || v === 0) return { bg: 'transparent', txt: '—', cls: 'text-graphite-300' };
    const intensity = v / max;
    const bg = `rgba(79, 70, 229, ${0.08 + intensity * 0.72})`;
    return { bg, txt: metric === 'spend' ? fmtUsd(v) : fmtCpt(v), cls: intensity > 0.55 ? 'text-white' : 'text-graphite-800' };
  };
  return (
    <div className="overflow-x-auto px-4 pb-4">
      <table className="w-full text-[11px] border-separate" style={{ borderSpacing: 3 }}>
        <thead>
          <tr>
            <th className="text-left text-graphite-500 font-medium px-2">Team</th>
            {cols.map(c => <th key={c} className="text-center text-graphite-500 font-medium px-1 py-1">{c}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, ri) => (
            <tr key={r}>
              <td className="text-graphite-700 font-medium px-2 whitespace-nowrap">{r}</td>
              {cols.map((c, ci) => {
                const s = cell(grid[ri][ci]);
                return (
                  <td key={c} className={`text-center rounded ${s.cls}`} style={{ background: s.bg }} title={`${r} × ${c}`}>
                    <span className="block px-2 py-2 font-medium tabular-nums">{s.txt}</span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-[10px] text-slate-400 mt-2">Empty cells = no activity for that combination.</p>
    </div>
  );
}

// ===========================================================================
// Tab 2 — Chargeback Dashboard
// ===========================================================================
