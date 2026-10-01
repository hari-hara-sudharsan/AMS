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
import { Surface } from '@/components/ui/Surface';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { DataTable, DataTablePanel } from '@/components/ui/DataTable';
export function BreakdownTab({ data, loading, dim, setDim, interactive, onRowClick }: {
  data: AttributionBreakdownResponse | null; loading: boolean;
  dim: BreakdownDimension; setDim: (d: BreakdownDimension) => void;
  interactive?: boolean;
  onRowClick?: (tagValue: string) => void;
}) {
  const [metric, setMetric] = useState<'spend' | 'cost_task'>('spend');
  const [search, setSearch] = useState('');
  const [sortKey, setSortKey] = useState<'spend' | 'tasks'>('spend');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  let rows = data?.dimensions?.[dim] ?? [];
  if (interactive && search.trim()) {
    const q = search.trim().toLowerCase();
    rows = rows.filter((r) => r.tag_value.toLowerCase().includes(q));
  }
  if (interactive) {
    rows = [...rows].sort((a, b) => {
      const av = sortKey === 'spend' ? a.spend_usd : a.task_count;
      const bv = sortKey === 'spend' ? b.spend_usd : b.task_count;
      return sortDir === 'asc' ? av - bv : bv - av;
    });
  }

  return (
    <div className="space-y-6">
      <Surface padding="sm">
        <p className="text-[10px] font-semibold text-graphite-400 uppercase tracking-[0.12em] mb-3">Break down by</p>
        <div className="flex flex-wrap gap-1.5">
          {DIM_ORDER.map(d => (
            <button
              key={d}
              type="button"
              onClick={() => setDim(d)}
              className={[
                'px-3 py-1.5 rounded-xl text-xs font-medium transition-colors duration-200 ams-focus-ring',
                dim === d
                  ? 'bg-graphite-950 text-white shadow-ams-sm'
                  : 'bg-canvas-100 text-graphite-600 hover:bg-canvas-200/80 hover:text-graphite-900',
              ].join(' ')}
            >
              {DIM_LABELS[d]}
            </button>
          ))}
        </div>
      </Surface>

      {interactive && (
        <input
          type="search"
          placeholder="Search tag values…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="w-full max-w-md rounded-xl border border-graphite-200 px-3 py-2 text-sm mb-3"
        />
      )}

      <DataTablePanel
        title={`Spend by ${DIM_LABELS[dim]}`}
        description="Scan spend, share, and unit economics for each tag value."
      >
        {loading ? <Loading /> : rows.length === 0 ? (
          <Empty msg={`No ${DIM_LABELS[dim]} tags found for this project and window.`} />
        ) : (
          <DataTable>
            <thead>
              <tr>
                <th className="text-left">Tag value</th>
                <th className="text-right">
                  {interactive ? (
                    <button type="button" className="font-semibold" onClick={() => { setSortKey('spend'); setSortDir(sortDir === 'desc' ? 'asc' : 'desc') }}>
                      Spend
                    </button>
                  ) : 'Spend'}
                </th>
                <th className="text-left w-40">% of total</th>
                <th className="text-right">
                  {interactive ? (
                    <button type="button" className="font-semibold" onClick={() => { setSortKey('tasks'); setSortDir(sortDir === 'desc' ? 'asc' : 'desc') }}>
                      Tasks
                    </button>
                  ) : 'Tasks'}
                </th>
                <th className="text-right">Cost / task</th>
                <th className="text-right">Avg tokens / task</th>
                <th className="text-right">MoM</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(r => {
                const badge = badgeStyle(r.badge);
                const mom = fmtMom(r.mom_pct);
                return (
                  <tr
                    key={r.tag_value}
                    className={onRowClick ? 'cursor-pointer hover:bg-canvas-50' : undefined}
                    onClick={onRowClick ? () => onRowClick(r.tag_value) : undefined}
                  >
                    <td>
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="font-medium text-graphite-900 truncate">{r.tag_value}</span>
                        {badge && (
                          <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded-md shrink-0 ${badge.cls}`}>
                            {badge.text}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="numeric">{fmtUsd(r.spend_usd)}</td>
                    <td>
                      <div className="flex items-center gap-2 min-w-[8rem]">
                        <div className="flex-1 h-1.5 bg-canvas-200 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-accent-500 rounded-full transition-[width] duration-300"
                            style={{ width: `${Math.min(r.pct_of_total, 100)}%` }}
                          />
                        </div>
                        <span className="text-caption text-graphite-500 tabular-nums w-10 text-right shrink-0">
                          {r.pct_of_total.toFixed(1)}%
                        </span>
                      </div>
                    </td>
                    <td className="numeric text-graphite-600">{fmtInt(r.task_count)}</td>
                    <td className="numeric text-graphite-600">{fmtCpt(r.cost_per_task)}</td>
                    <td className="numeric text-graphite-600">{fmtTokens(r.avg_tokens_per_task)}</td>
                    <td className={`numeric font-medium ${mom.cls}`}>{mom.text}</td>
                  </tr>
                );
              })}
            </tbody>
          </DataTable>
        )}
        {data?.truncated && (
          <p className="px-5 py-2 text-caption text-warning-600 border-t border-graphite-100/90">
            1,000-trace cap hit — values may be approximate
          </p>
        )}
      </DataTablePanel>

      <Surface padding="sm" className="overflow-hidden">
        <SectionHeader
          title="Cross-dimension heatmap — team × use case"
          description="Which teams spend on which task types. Unexpected cells may indicate anomalies worth investigating."
          action={
            <div className="flex items-center gap-0.5 rounded-xl bg-canvas-100 p-1" role="group" aria-label="Heatmap metric">
              {(['spend', 'cost_task'] as const).map(m => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setMetric(m)}
                  aria-pressed={metric === m}
                  className={[
                    'px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ams-focus-ring',
                    metric === m ? 'bg-white text-graphite-900 shadow-ams-sm' : 'text-graphite-500 hover:text-graphite-800',
                  ].join(' ')}
                >
                  {m === 'spend' ? 'Spend' : 'Cost / task'}
                </button>
              ))}
            </div>
          }
          className="mb-4"
        />
        {loading ? <Loading /> : data ? <Heatmap data={data} metric={metric} /> : <Empty msg="No heatmap data for this window." />}
      </Surface>
    </div>
  );
}
