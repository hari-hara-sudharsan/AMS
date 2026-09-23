'use client';

/**
 * Spend broken down by the selected dimension.
 */
import { type AttributionBreakdownResponse, type BreakdownDimension } from '../../../lib/types';
import { useState } from 'react';
import { DIM_LABELS, DIM_ORDER, badgeStyle } from '../lib/dimensions';
import { fmtCpt, fmtInt, fmtMom, fmtTokens, fmtUsd } from '../lib/format';
import { Heatmap } from './Heatmap';
import { Empty, Loading } from './Placeholders';

export function BreakdownTab({ data, loading, dim, setDim }: {
  data: AttributionBreakdownResponse | null; loading: boolean;
  dim: BreakdownDimension; setDim: (d: BreakdownDimension) => void;
}) {
  const [metric, setMetric] = useState<'spend' | 'cost_task'>('spend');
  const rows = data?.dimensions?.[dim] ?? [];

  return (
    <div className="space-y-4">
      {/* Break-down-by toggle */}
      <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
        <p className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider mb-2">Break down by</p>
        <div className="flex flex-wrap gap-1.5">
          {DIM_ORDER.map(d => (
            <button key={d} onClick={() => setDim(d)}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors ${dim === d ? 'bg-[#2e308e] text-white' : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50'}`}>
              {DIM_LABELS[d]}
            </button>
          ))}
        </div>
      </div>

      {/* Spend table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3">
          <h3 className="text-sm font-semibold text-slate-800">Spend by {DIM_LABELS[dim]}</h3>
          <p className="text-xs text-slate-400">Click any row for agent breakdown</p>
        </div>
        {loading ? <Loading /> : rows.length === 0 ? <Empty msg={`No ${DIM_LABELS[dim]} tags found for this project and window.`} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-50 text-slate-400 text-[10px] uppercase tracking-wide">
                  <th className="text-left px-4 py-2 font-medium">Tag Value</th>
                  <th className="text-right px-4 py-2 font-medium">Spend</th>
                  <th className="text-left px-4 py-2 font-medium w-40">% of Total</th>
                  <th className="text-right px-4 py-2 font-medium">Tasks</th>
                  <th className="text-right px-4 py-2 font-medium">Cost/Task</th>
                  <th className="text-right px-4 py-2 font-medium">Avg Tokens/Task</th>
                  <th className="text-right px-4 py-2 font-medium">MoM</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => {
                  const badge = badgeStyle(r.badge);
                  const mom = fmtMom(r.mom_pct);
                  return (
                    <tr key={r.tag_value} className={`border-t border-slate-100 ${i % 2 ? 'bg-slate-50/40' : ''}`}>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-slate-700">{r.tag_value}</span>
                          {badge && <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded ${badge.cls}`}>{badge.text}</span>}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-semibold text-slate-800">{fmtUsd(r.spend_usd)}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                            <div className="h-full bg-blue-500 rounded-full" style={{ width: `${Math.min(r.pct_of_total, 100)}%` }} />
                          </div>
                          <span className="text-slate-400 tabular-nums w-10 text-right">{r.pct_of_total.toFixed(1)}%</span>
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-500 tabular-nums">{fmtInt(r.task_count)}</td>
                      <td className="px-4 py-2.5 text-right font-mono text-slate-600">{fmtCpt(r.cost_per_task)}</td>
                      <td className="px-4 py-2.5 text-right text-slate-500 tabular-nums">{fmtTokens(r.avg_tokens_per_task)}</td>
                      <td className={`px-4 py-2.5 text-right font-medium tabular-nums ${mom.cls}`}>{mom.text}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {data?.truncated && <p className="px-4 py-2 text-[10px] text-amber-500">⚠ 1,000-trace cap hit — values may be approximate</p>}
      </div>

      {/* Heatmap */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 flex items-start gap-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-800">Cross-Dimension Heatmap — Team × Usecase</h3>
            <p className="text-xs text-slate-400">Which team spends on which task types. Unexpected cells indicate anomalies worth investigating.</p>
          </div>
          <div className="ml-auto flex items-center gap-0.5 bg-slate-100 rounded-lg p-0.5">
            {(['spend', 'cost_task'] as const).map(m => (
              <button key={m} onClick={() => setMetric(m)}
                className={`px-2.5 py-1 rounded-md text-[11px] font-medium ${metric === m ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500'}`}>
                {m === 'spend' ? 'Spend' : 'Cost/Task'}
              </button>
            ))}
          </div>
        </div>
        {loading ? <Loading /> : !data || data.heatmap.rows.length === 0 ? <Empty msg="No team/usecase tagged traces found." /> : (
          <Heatmap data={data} metric={metric} />
        )}
      </div>
    </div>
  );
}
